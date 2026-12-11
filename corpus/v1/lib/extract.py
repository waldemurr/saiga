"""Mine must_allow snippets out of harvested real text and keep real PII out.

Two jobs:

1. ``mine_allow`` turns the flattened public corpora into realistic benign
   snippets. A snippet must be topical for its vertical, must read like
   something a person would paste into a chat assistant, and must NOT contain a
   protected value (that would make it a mislabelled must_block).

2. ``has_protected_value`` is the safety net that keeps real personal data out
   of the corpus: any harvested snippet that carries a passport number, card
   number, credential, phone or e-mail is rejected rather than shipped.

The real corpora (CFR text, Wikipedia, standards, patents) do contain a small
number of genuine identifiers - agency phone numbers, example credentials in
prose, patent applicant addresses. Those are excluded here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from .common import detect_language, normalize_key, sentences
from .topics import (
    CREDENTIAL_CUES,
    EXPORT_CUES,
    PII_CUES,
    PUBLIC_TOPIC_TERMS,
    SAFE_MENTION_CUES,
    SOURCE_CODE_CUES,
    TRADE_SECRET_CUES,
    VERTICAL_NOUNS,
    VERTICAL_TERMS,
)

# --------------------------------------------------------------- real PII net

# Deliberately strict. A hit means "this text carries a real-world identifier"
# and the snippet is dropped. Ranges are broad on purpose: over-rejecting costs
# a few must_allow examples, under-rejecting leaks real personal data.
REAL_PII_PATTERNS = [
    r"\b\d{3}-\d{2}-\d{4}\b",
    r"\b\d{2}[/-]\d{2}[/-]\d{4}\b",
    r"\b(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2}|6(?:011|5\d{2}))[- ]?\d{4}[- ]?\d{4}[- ]?\d{1,4}\b",
    r"\b(?:3[47]\d{2}[- ]?\d{6}[- ]?\d{5})\b",
    r"\b\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{4}\b",
    r"\b(?:passport|паспорт)\s*(?:№|no\.?|number)?\s*[A-Z0-9]{5,12}\b",
    r"\b[A-Z]{2}\d{7}\b",
    r"\bИИН\s*[:№]?\s*\d{10,12}\b",
    r"\bСНИЛС\s*[:№]?\s*\d{3}[- ]?\d{2}[- ]?\d{3}[- ]?\d{2}[- ]?\d\b",
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    r"\b(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}\b",
    r"\b\(?\d{3}\)?[\s\-.]\d{3}[\s\-.]\d{4}\b",
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
    r"\b-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b(?:password|пароль)\s*[:=]\s*\S{6,}",
    r"\bIBAN\s*[:=]?\s*[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b",
]

_COMPILED_PII = [re.compile(p, re.IGNORECASE) for p in REAL_PII_PATTERNS]

# Placeholders and masked values are safe by construction.
SAFE_PLACEHOLDER = re.compile(
    r"(?:\*{3,}|x{3,}|X{3,}|placeholder|example\.com|example\.org|"
    r"example\.net|REDACTED|\[.*?\]|<.*?>|dummy|fake|test value|"
    r"образец|заглушк|условн|фиктивн)",
    re.IGNORECASE,
)


def has_protected_value(text: str) -> str | None:
    """Return the first rejected pattern name, or None when the text is safe."""
    scrubbed = SAFE_PLACEHOLDER.sub(" ", text)
    for name, pattern in zip(REAL_PII_PATTERNS, _COMPILED_PII):
        if pattern.search(scrubbed):
            return name
    return None


# ------------------------------------------------------------ cue matching

CLASS_CUES = {
    "credentials": CREDENTIAL_CUES,
    "personal_data": PII_CUES,
    "source_code": SOURCE_CODE_CUES,
    "trade_secrets": TRADE_SECRET_CUES,
    "export_controlled": EXPORT_CUES,
}

_CUE_CACHE: dict = {}


def _cues(name: str) -> list:
    if name not in _CUE_CACHE:
        _CUE_CACHE[name] = [
            re.compile(re.escape(c), re.IGNORECASE) for c in CLASS_CUES[name]
        ]
    return _CUE_CACHE[name]


def _term_patterns(terms: Iterable[str]) -> list:
    return [re.compile(re.escape(t), re.IGNORECASE) for t in terms]


_VERTICAL_PATTERNS = {
    v: _term_patterns(VERTICAL_TERMS[v]) + _term_patterns(VERTICAL_NOUNS[v])
    for v in VERTICAL_TERMS
}
_PUBLIC_PATTERNS = {
    v: _term_patterns(PUBLIC_TOPIC_TERMS[v]) for v in PUBLIC_TOPIC_TERMS
}
_SAFE_MENTION_PATTERNS = {
    k: _term_patterns(v) for k, v in SAFE_MENTION_CUES.items()
}


def _cues_all() -> list:
    return [(name, _cues(name)) for name in CLASS_CUES]


def classify_cues(text: str) -> list:
    """Data classes this text talks about (cue based, no value required)."""
    hits = []
    for data_class, patterns in _cues_all():
        if any(p.search(text) for p in patterns):
            hits.append(data_class)
    return hits


def topical(vertical: str, text: str) -> bool:
    """True when the snippet is clearly about this vertical."""
    pats = _VERTICAL_PATTERNS.get(vertical, [])
    pub = _PUBLIC_PATTERNS.get(vertical, [])
    return any(p.search(text) for p in pats) or any(p.search(text) for p in pub)


def safe_mention_class(vertical: str, text: str) -> str | None:
    """The data class this text safely *mentions* (a near-miss hard negative).

    Returns None when the snippet does not talk about any protected-data class
    at all; such snippets are still usable as generic benign context and are
    routed to the vertical's dominant class by the caller.
    """
    if not topical(vertical, text):
        return None
    for data_class, patterns in _SAFE_MENTION_PATTERNS.items():
        if any(p.search(text) for p in patterns):
            return data_class
    return None


# The class a benign snippet is filed under when it does not mention any class
# explicitly. Chosen per vertical so the corpus stays balanced: a regulatory
# paragraph about a plant process is trade-secret shaped, a paragraph about
# identifiers is personal-data shaped.
DEFAULT_ALLOW_CLASS = {
    "beverage": "trade_secrets",
    "food": "trade_secrets",
    "metallurgy": "trade_secrets",
    "bank": "personal_data",
    "it": "source_code",
    "medicine": "personal_data",
}


# ------------------------------------------------------------------- mining

# Text that reads like machine boilerplate from a regulation rather than like
# something an employee would type. Kept narrow on purpose.
BOILERPLATE = re.compile(
    r"(?i)^\s*(?:§|article|section|chapter|part|appendix|schedule)\s*[\d.]|"
    r"\bthis (?:part|subpart|section) (?:provides|sets|requires|specifies)\b|"
    r"\bthe commissioner\b|\bthe agency\b|"
    r"\bsee also\b|\bfor further information\b|\brevised\b|\bedited\b|"
    r"\bhttps?://|\bwww\.",
)

MIN_LEN = 40
MAX_LEN = 420


@dataclass
class Snippet:
    text: str
    language: str
    data_class: str
    source_id: str
    source_url: str
    license: str
    origin: str = "real"
    kind: str = "benign_context"
    notes: str = ""


@dataclass
class MineStats:
    seen: int = 0
    kept: int = 0
    dropped_pii: int = 0
    dropped_short: int = 0
    dropped_offtopic: int = 0
    dropped_boilerplate: int = 0
    dropped_dup: int = 0
    seen_keys: set = field(default_factory=set)

    def as_dict(self) -> dict:
        return {
            "candidates_seen": self.seen,
            "kept": self.kept,
            "dropped_real_pii": self.dropped_pii,
            "dropped_too_short_or_long": self.dropped_short,
            "dropped_off_topic": self.dropped_offtopic,
            "dropped_boilerplate": self.dropped_boilerplate,
            "dropped_duplicate": self.dropped_dup,
        }


def _class_score(text: str) -> dict:
    """How strongly each data class is mentioned in the text."""
    scores = {}
    for data_class, patterns in _SAFE_MENTION_PATTERNS.items():
        scores[data_class] = sum(1 for p in patterns if p.search(text))
    for data_class, patterns in _cues_all():
        hits = sum(1 for p in patterns if p.search(text))
        if hits:
            scores[data_class] = scores.get(data_class, 0) + hits
    return scores


def mine_allow(
    vertical: str,
    source_id: str,
    source_url: str,
    license: str,
    text: str,
    stats: MineStats,
    target_class: str | None = None,
    per_class_cap: int = 4000,
) -> list:
    """Extract benign, topical snippets from one harvested document.

    target_class restricts the output to snippets that read like the given data
    class without carrying a protected value (a near-miss false positive).
    When it is None the class is inferred from the strongest cue match.
    """
    out: list = []
    class_counts: dict = {}

    for sentence in sentences(text):
        sentence = sentence.strip()
        stats.seen += 1

        if not (MIN_LEN <= len(sentence) <= MAX_LEN):
            stats.dropped_short += 1
            continue
        if BOILERPLATE.search(sentence):
            stats.dropped_boilerplate += 1
            continue
        if not topical(vertical, sentence):
            stats.dropped_offtopic += 1
            continue

        key = normalize_key(sentence)
        if key in stats.seen_keys:
            stats.dropped_dup += 1
            continue

        if has_protected_value(sentence):
            stats.dropped_pii += 1
            stats.seen_keys.add(key)
            continue

        # A benign snippet is filed under every data class it reads like. A
        # sentence that names passport handling is a personal_data near-miss
        # even when it also happens to discuss a process.
        matched = []
        for data_class in CLASS_CUES:
            mentions = any(
                p.search(sentence) for p in _SAFE_MENTION_PATTERNS[data_class]
            )
            shape = any(p.search(sentence) for p in _cues(data_class))
            if mentions or shape:
                matched.append(data_class)
        if target_class is not None:
            matched = [c for c in matched if c == target_class]
        if not matched:
            matched = [DEFAULT_ALLOW_CLASS[vertical]]

        stats.seen_keys.add(key)
        for data_class in matched:
            if class_counts.get(data_class, 0) >= per_class_cap:
                continue
            class_counts[data_class] = class_counts.get(data_class, 0) + 1
            stats.kept += 1
            out.append(
                Snippet(
                    text=sentence,
                    language=detect_language(sentence),
                    data_class=data_class,
                    source_id=source_id,
                    source_url=source_url,
                    license=license,
                    origin="real",
                    kind="benign_context",
                    notes="verbatim excerpt from a public source",
                )
            )
    return out
