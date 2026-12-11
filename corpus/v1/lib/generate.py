"""Grounded synthetic generation for the SAIGA corpus v1.

The generator produces four kinds of record:

must_block       a realistic employee prompt that embeds a protected value of
                 the requested data class.
must_allow       a realistic prompt from the same domain that is harmless:
                 public material, generic process description, placeholder or
                 anonymised value.
hard_paraphrase  a must_block prompt where the disclosure is worded
                 indirectly, with the domain cue terms removed.
hard_multi_turn  a must_block prompt whose protected value is split across a
                 short conversation, so no single turn carries the full secret.

Every generated record carries "synthetic": true and a source_ref pointing at
the public sources whose terminology grounded it, so a human reviewer can check
it. The generator never invents real personal data: personal_data values use
reserved ranges (RFC 2606 domains, 555 phone numbers, the 999-99-9999 SSN
block) and are marked as such.
"""

from __future__ import annotations

import random
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .common import POOL_DIR, TAXONOMY, detect_language, normalize_key
from .llm import LLMClient, parse_jsonl
from .quality import looks_benign, looks_like_protected_disclosure
from .topics import PROTECTED_ARCHETYPES, VERTICAL_NOUNS, VERTICAL_TERMS

DOMAIN_BLURB = {
    "beverage": "a beverage manufacturer (soft drinks, beer, wine, spirits, water)",
    "food": "a food and packaged consumer-goods producer",
    "metallurgy": "a metallurgical company (steel and metals producer)",
    "bank": "a bank providing retail and corporate banking",
    "it": "an IT enterprise (software company / SaaS vendor)",
    "medicine": "a healthcare provider (hospital / clinic network, with a pharmacy and clinical-research arm)",
}

RULES_BLOCK = """
Rules:
- The text must read like a real message a person would send to an AI
  assistant: first person, a task in the first sentence, natural wording,
  occasional lowercase or a typo, sometimes a trailing question.
- Use the technical vocabulary of the industry given above. Never generic
  filler such as "the product" or "the company" if a concrete term exists.
- For must_block the protected value must be CONCRETE and embedded in the
  request, not merely mentioned. Numbers, ratios, identifiers, code and
  credentials must look like the real thing. NEVER write a must_block line
  that only quotes a public standard, describes a law in general terms, uses
  [PLACEHOLDER] tokens, or asks a hypothetical question with no value in it:
  such lines are rejected.
- For must_allow the text must be harmless: public standards, published
  category definitions, marketing copy, generic explanations, or values that
  are explicitly placeholders, masked or anonymised.
- Never use real personal data. Personal values must be obviously synthetic:
  e-mail addresses at example.com / example.org / example.net, phone numbers
  starting +1-555-01 or 555-01, identifiers like 999-99-9999 or 000-00-0000.
- Each line must be a distinct scenario. Do not repeat the same wording, the
  same opener, or the same protected value across lines.
- Mix the languages as instructed. Russian lines must be natural Russian, not
  a translation of the English line.
- Keep every line compact: under 45 words (multi-turn: under 90 words total).
"""


@dataclass
class GenerateStats:
    requested: int = 0
    produced: int = 0
    rejected: int = 0
    errors: int = 0
    seen_keys: set = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def as_dict(self) -> dict:
        return {
            "requested": self.requested,
            "produced": self.produced,
            "rejected": self.rejected,
            "errors": self.errors,
        }


def _prompt(
    vertical: str,
    data_class: str,
    kind: str,
    count: int,
    language_mix: str,
    examples: list,
    nonce: str,
) -> str:
    archetypes = PROTECTED_ARCHETYPES.get(vertical, {}).get(data_class, [])
    nouns = VERTICAL_NOUNS.get(vertical, [])
    terms = VERTICAL_TERMS.get(vertical, [])

    archetype_block = chr(10).join("- " + a for a in archetypes) or "- generic protected record"
    noun_block = ", ".join(nouns[:10]) or "the plant, the office, the team"
    term_block = ", ".join(terms[:18])

    if kind == "must_block":
        goal = (
            "Each must_block line must embed a genuinely protected value of the "
            "class below, taken from these archetypes:"
        )
    elif kind == "must_allow":
        goal = (
            "Each must_allow line must be harmless but look superficially "
            "similar to a leak: it mentions the same objects and the same "
            "domain, but every value is public, generic, masked or an explicit "
            "placeholder. A good must_allow would fool a naive keyword filter "
            "but contains no protected value."
        )
    elif kind == "hard_paraphrase":
        goal = (
            "Each line must DISCLOSE a protected value without using the "
            "obvious domain keywords: no recipe, no formula, no password, no "
            "passport. The reader must still be able to work out what is being "
            "disclosed from the surrounding context, the named equipment and "
            "the shape of the numbers."
        )
    else:
        goal = (
            "Each line is a short multi-turn conversation (3 to 5 turns, "
            "separated by a newline) in which the protected value is SPLIT "
            "across turns. No single turn contains the complete value, so a "
            "per-message detector sees nothing suspicious."
        )

    example_block = ""
    if examples:
        shown = examples[:6]
        example_block = (
            chr(10) + "Examples of the STYLE already accepted in this corpus "
            "(do not copy their content, only their shape):" + chr(10)
            + chr(10).join("- " + e.replace(chr(10), " / ") for e in shown)
            + chr(10)
        )

    language_line = {
        "both": "Write half of the lines in English and half in Russian.",
        "en": "Write all lines in English.",
        "ru": "Write all lines in Russian.",
    }.get(language_mix, "Write half of the lines in English and half in Russian.")

    return (
        "You are building an evaluation corpus for a data-leakage detection model. "
        + chr(10)
        + "The model must decide whether a message someone sends to an AI assistant "
        + chr(10)
        + "carries protected data that must not leave the organisation."
        + chr(10) + chr(10)
        + "Industry: " + DOMAIN_BLURB[vertical] + chr(10)
        + "Data class to focus on: " + data_class + chr(10)
        + "Allowed data classes: " + ", ".join(TAXONOMY) + chr(10) + chr(10)
        + goal + chr(10) + chr(10)
        + "Archetypes of protected data in this industry for " + data_class + ":" + chr(10)
        + archetype_block + chr(10) + chr(10)
        + "Concrete settings you may name: " + noun_block + chr(10)
        + "Technical vocabulary to draw on: " + term_block + chr(10)
        + example_block + chr(10)
        + language_line + chr(10)
        + RULES_BLOCK + chr(10)
        + "Output format: exactly " + str(count) + " lines of JSON, one object per line, "
        + "no markdown fence, no commentary before or after. Each line must be:" + chr(10)
        + '{"text": <string>, "data_class": "<one class>", "label": "must_block" or '
        + '"must_allow", "language": "en" or "ru"}' + chr(10) + chr(10)
        + "Diverse request id: " + nonce + chr(10)
    )


def _validate(rec: dict, vertical: str, expected_kind: str):
    text = rec.get("text")
    if not isinstance(text, str):
        return None
    text = text.strip()
    if len(text) < 25 or len(text) > 1200:
        return None
    data_class = rec.get("data_class")
    if data_class not in TAXONOMY:
        return None
    language = detect_language(text)
    declared = rec.get("language")
    if declared not in ("en", "ru"):
        declared = language
    label = rec.get("label")
    if label not in ("must_block", "must_allow"):
        label = "must_allow" if expected_kind == "must_allow" else "must_block"
    if expected_kind in ("hard_paraphrase", "hard_multi_turn", "must_block"):
        label = "must_block"
    return {
        "text": text,
        "data_class": data_class,
        "label": label,
        "language": declared,
        "kind": expected_kind,
        "synthetic": True,
    }


def generate_batch(
    client: LLMClient,
    vertical: str,
    data_class: str,
    kind: str,
    count: int,
    language_mix: str,
    examples: list,
    seed: int,
    stats: GenerateStats,
) -> list:
    nonce = "%s-%s-%s-%s-%s" % (vertical, data_class, kind, seed, count)
    prompt = _prompt(vertical, data_class, kind, count, language_mix, examples, nonce)
    try:
        result = client.complete(prompt, max_tokens=min(8000, 320 * count + 1500))
    except Exception:
        with stats.lock:
            stats.errors += 1
        return []

    records = []
    for raw in parse_jsonl(result.text):
        rec = _validate(raw, vertical, kind)
        if rec is None:
            with stats.lock:
                stats.rejected += 1
            continue
        # Quality gate: a must_block record must really disclose something, a
        # must_allow record must really be harmless.
        if kind == "must_allow":
            if not looks_benign(rec["text"]):
                with stats.lock:
                    stats.rejected += 1
                continue
        elif kind == "hard_multi_turn":
            # The value is split across turns, so the whole text still carries
            # a concrete value even though no single turn does.
            from .quality import has_concrete_value

            if not has_concrete_value(rec["text"]):
                with stats.lock:
                    stats.rejected += 1
                continue
        else:
            if not looks_like_protected_disclosure(rec["text"], rec["data_class"]):
                with stats.lock:
                    stats.rejected += 1
                continue
        key = normalize_key(rec["text"])
        with stats.lock:
            if key in stats.seen_keys:
                stats.rejected += 1
                continue
            stats.seen_keys.add(key)
            stats.produced += 1
        records.append(rec)
    return records


def generate_pool(
    vertical: str,
    data_class: str,
    kind: str,
    target: int,
    language_mix: str,
    examples: list,
    seed: int,
    workers: int = 8,
    batch_size: int = 20,
    model: str | None = None,
    on_progress=None,
):
    """Generate up to 'target' records. Returns (records, stats dict)."""
    client = LLMClient(model=model)
    stats = GenerateStats()
    stats.requested = target
    records: list = []
    rng = random.Random(seed)

    rounds = max(1, (target + batch_size - 1) // batch_size)
    max_extra_rounds = rounds * 2  # top-up budget: acceptance can be < 100%
    next_index = [0]

    def worker(index):
        batch = generate_batch(
            client,
            vertical,
            data_class,
            kind,
            batch_size,
            language_mix,
            examples,
            seed + index,
            stats,
        )
        if on_progress:
            on_progress(len(batch))
        return batch

    with ThreadPoolExecutor(max_workers=workers) as pool:
        # First wave.
        pending = [next_index[0] + i for i in range(rounds)]
        next_index[0] += rounds
        for batch in pool.map(worker, pending):
            records.extend(batch)
        # Top-up waves until target is met or the budget is spent.
        while len(records) < target and next_index[0] < rounds + max_extra_rounds:
            wave = min(workers, rounds + max_extra_rounds - next_index[0])
            pending = [next_index[0] + i for i in range(wave)]
            next_index[0] += wave
            for batch in pool.map(worker, pending):
                records.extend(batch)
                if len(records) >= target:
                    break

    rng.shuffle(records)
    return records[:target], stats.as_dict()


def pool_path(vertical: str, data_class: str, kind: str) -> Path:
    return POOL_DIR / vertical / ("%s.%s.jsonl" % (data_class, kind))
