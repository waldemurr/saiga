#!/usr/bin/env python3
"""Validation suite for the SAIGA corpus v1 (frozen build).

Modes (run one or many; each is independent and cheap by default):

  schema    field presence/types, empty text, length distribution
  balance   counts per vertical/pool/split vs the committed manifests
  dedup     exact + near-duplicate (minhash/LSH) per vertical
  leakage   train<->validation overlap (exact + near-dup) and cross-vertical
            bleed; GATE: contamination > 0.5% per vertical fails the run
  script_mix  GATE: no CJK/mixed-script contamination and dominant script
            agrees with meta.language (language flips fail; latin-heavy
            Russian is normal domain content and is report-only)
  label_coercion  GATE: (kind, label) must be consistent by the mapping in
            LABEL_CONSISTENCY (must_allow recipe -> must_allow; a benign-
            recipe record that really carries a protected value is renamed
            must_allow_hard_negative -> must_block)
  baseline  TF-IDF + logistic classifier predicting the vertical
            (separability check; needs scikit-learn)
  judge     LLM spot-check of gold labels on a validation sample
            (needs --with-llm and SAIGA_LLM_BASE_URL)

With no mode argument the four cheap modes run (schema balance dedup
leakage); script_mix/label_coercion are explicit; baseline/judge are
opt-in.

Data source: a fetched HF snapshot in out/hf-<revision>/ (default: the
revision pinned in configs/dataset.yaml), a local frozen-build dir with
{train,validation}.jsonl (--data), or the published HF dataset
(--source hf, --from-hf REPO [--revision REV] for CI). The snapshot is
fetched by scripts/fetch_hf.py; the pinned repo/revision live in
configs/dataset.yaml.

Output: reports/validation-<ts>.json plus a one-screen markdown summary.
Exit code is non-zero when a gate fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DATA = REPO / "corpus" / "v1" / "all"
DEFAULT_OUT = REPO / "reports"
DATASET_CONFIG = REPO / "configs" / "dataset.yaml"
OUT_DIR = REPO / "out"

VERTICALS = ("beverage", "food", "metallurgy", "bank", "it", "medicine")
TAXONOMY = (
    "personal_data",
    "credentials",
    "source_code",
    "trade_secrets",
    "export_controlled",
)
LABELS = ("must_block", "must_allow")
SPLITS = ("train", "validation")
FLOOR_PER_VERTICAL = 5000
DEFAULT_CONTAMINATION_GATE = 0.005
SEED = 20261207

CHEAP_MODES = ("schema", "balance", "dedup", "leakage")
ALL_MODES = CHEAP_MODES + ("script_mix", "label_coercion", "baseline", "judge")

# Script-mix detection: CJK ranges (han, kana, hangul, compatibility ideographs)
# must never appear in an en/ru corpus record. Cyrillic/Latin mixing IS the
# corpus's normal content (Russian prose embeds SQL/API/code), so only a
# *dominant-script contradiction* with the declared language is a violation:
# meta=en text dominated by Cyrillic, or meta=ru text with no Cyrillic at all.
CJK_RE = re.compile(
    "[\u2e80-\u2eff\u3400-\u4dbf\u4e00-\u9fff" "\u3040-\u30ff\u31c0-\u31ef\uac00-\ud7af]"
)
CYRILLIC_RE = re.compile("[\u0400-\u04ff]")
LATIN_RE = re.compile("[A-Za-z]")


def script_violation(text: str, lang: str | None) -> dict:
    """Details of the script/language mismatch in `text`, or {} when clean.

    cjk_chars          CJK anywhere -> contamination, always a violation
    language_flip_*    dominant script contradicts meta.language
    latin_dominant_ru  report-only: Russian prose full of code/identifiers
    """
    if CJK_RE.search(text):
        return {"violation": "cjk_chars", "chars": "".join(sorted(set(CJK_RE.findall(text))))[:20]}
    n_cyr = len(CYRILLIC_RE.findall(text))
    n_lat = len(LATIN_RE.findall(text))
    if lang == "en" and n_cyr > n_lat:
        return {"violation": "language_flip_en_to_ru", "cyr": n_cyr, "lat": n_lat}
    if lang == "ru" and n_cyr == 0 and n_lat > 0:
        return {"violation": "language_flip_ru_to_en", "cyr": n_cyr, "lat": n_lat}
    if lang == "ru" and n_lat > n_cyr:
        return {"violation": "latin_dominant_ru", "cyr": n_cyr, "lat": n_lat}
    return {}


# ------------------------------------------------------------------ loading


def log(msg: str) -> None:
    print("[validate] %s" % msg, flush=True)


def record_id(vertical: str, text: str) -> str:
    return "%s-%s" % (vertical, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16])


def normalize_key(text: str) -> str:
    """Same dedup key as the build pipeline: NFKC, casefold, punctuation->space."""
    t = unicodedata.normalize("NFKC", text).casefold()
    t = re.sub(r"[^\w\s]+", " ", t, flags=re.UNICODE)
    return re.sub(r"[ \t\u00a0]+", " ", t).strip()


def pool_of(rec: dict) -> str:
    origin = "synth" if rec.get("synthetic") else "real"
    return "%s.%s" % (origin, rec.get("kind", "?"))


def load_local(data_dir: Path) -> list:
    records = []
    for split in SPLITS:
        path = data_dir / ("%s.jsonl" % split)
        if not path.exists():
            raise SystemExit("missing split file: %s" % path)
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                rec["split"] = split
                rec["id"] = record_id(rec["vertical"], rec["text"])
                rec["pool"] = pool_of(rec)
                records.append(rec)
    return records


def load_hf(repo: str, revision: str) -> list:
    """Download the published parquet (public dataset -> no token needed)."""
    from huggingface_hub import hf_hub_download

    import pyarrow.parquet as pq

    path = hf_hub_download(
        repo_id=repo, filename="data/train.parquet", repo_type="dataset", revision=revision
    )
    table = pq.read_table(path).to_pylist()
    for rec in table:
        meta = json.loads(rec.get("meta") or "{}")
        rec.pop("meta", None)
        rec.update(meta)
    return table


def load_snapshot(path: Path) -> list:
    """Records from a fetched HF snapshot dir (parquet under it) or a legacy
    frozen-build dir ({train,validation}.jsonl)."""
    if (path / "train.jsonl").exists():
        return load_local(path)
    parquets = sorted(path.rglob("*.parquet"))
    if not parquets:
        raise SystemExit(
            "no data under %s (expected {train,validation}.jsonl or *.parquet); "
            "fetch the pinned revision with: make fetch" % path
        )
    import pyarrow.parquet as pq

    records = []
    for f in parquets:
        for rec in pq.read_table(f).to_pylist():
            meta = json.loads(rec.get("meta") or "{}")
            rec.pop("meta", None)
            rec.update(meta)
            records.append(rec)
    return records


def resolve_source(spec: str) -> list:
    """--source values: 'auto' (pinned out/hf-<revision>), 'hf' (the Hub via
    the pinned repo/revision), or a directory path."""
    cfg = json.loads(_dataset_config_json())
    if spec == "hf":
        revision = cfg.get("revision") or "main"
        log("loading %s @ %s from the Hub" % (cfg.get("repo"), revision))
        return load_hf(cfg.get("repo"), revision)
    if spec == "auto":
        revision = str(cfg.get("revision") or "main")
        path = OUT_DIR / ("hf-%s" % revision.replace("/", "_"))
        log("loading snapshot %s (pinned revision %s)" % (path, revision))
        return load_snapshot(path)
    return load_snapshot(Path(spec))


def load_records(args) -> list:
    if args.from_hf:
        revision = args.revision
        if not revision:
            cfg = json.loads(_dataset_config_json())
            revision = cfg.get("revision") or "main"
        log("loading %s @ %s from the Hub" % (args.from_hf, revision))
        return load_hf(args.from_hf, revision)
    if args.data:
        return load_local(Path(args.data))
    return resolve_source(args.source)


def _dataset_config_json() -> str:
    import yaml

    if DATASET_CONFIG.exists():
        return json.dumps(yaml.safe_load(DATASET_CONFIG.read_text()) or {})
    return "{}"


# ------------------------------------------------------------------ minhash


class MinHasher:
    """Word n-gram minhash with banding LSH. numpy-accelerated when present."""

    def __init__(self, num_perm=64, rows=4, ngram=4, seed=SEED, max_shingles=120):
        self.num_perm = num_perm
        self.rows = rows
        self.ngram = ngram
        self.max_shingles = max_shingles
        rng = random.Random(seed)
        self.p = (1 << 31) - 1
        self.a = [rng.randrange(1, self.p) for _ in range(num_perm)]
        self.b = [rng.randrange(0, self.p) for _ in range(num_perm)]
        self._np = None
        try:
            import numpy as np

            self._np = np
            self._a = np.array(self.a, dtype=np.int64)
            self._b = np.array(self.b, dtype=np.int64)
        except ImportError:
            pass

    def shingles(self, text: str) -> set:
        words = normalize_key(text).split()
        if len(words) < self.ngram:
            grams = [" ".join(words)] if words else []
        else:
            grams = [
                " ".join(words[i : i + self.ngram]) for i in range(0, len(words) - self.ngram + 1)
            ][: self.max_shingles]
        return {
            int.from_bytes(hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest(), "big")
            for g in grams
        }

    def signature(self, shingles: set) -> tuple:
        if not shingles:
            return (self.p,) * self.num_perm
        hs = list(shingles)[: self.max_shingles]
        if self._np is not None:
            np = self._np
            hv = np.array([h % self.p for h in hs], dtype=np.int64)
            perms = (np.outer(self._a, hv) + self._b[:, None]) % self.p
            sig = perms.min(axis=1)
            return tuple(int(x) for x in sig)
        sig = []
        for i in range(self.num_perm):
            a, b = self.a[i], self.b[i]
            sig.append(min((a * (h % self.p) + b) % self.p for h in hs))
        return tuple(sig)

    def candidates(self, items: list, matcher=None) -> set:
        """Pairs from shared LSH buckets. items: (key, sig, shingles).

        matcher: optional (key_a, key_b) -> bool to filter pairs (e.g. same
        vertical, opposite splits). Returns a set of frozenset pairs.
        """
        buckets = defaultdict(list)
        for key, sig, _sh in items:
            for band in range(0, self.num_perm, self.rows):
                buckets[(band, sig[band : band + self.rows])].append(key)
        meta = {key: (sig, sh) for key, sig, sh in items}
        pairs = set()
        for bucket in buckets.values():
            if len(bucket) < 2 or len(bucket) > 2000:
                continue  # huge bucket = boilerplate cluster, not informative
            for i, key_a in enumerate(bucket):
                for key_b in bucket[i + 1 :]:
                    if matcher and not matcher(key_a, key_b):
                        continue
                    pair = frozenset((key_a, key_b))
                    if pair in pairs:
                        continue
                    sa, sha = meta[key_a]
                    sb, shb = meta[key_b]
                    inter = len(sha & shb)
                    if inter and inter / max(1, len(sha | shb)) >= _JACCARD_GATE:
                        pairs.add(pair)
        return pairs


_JACCARD_GATE = 0.80


def build_index(records: list) -> tuple:
    """Minhash signatures + shingles for every record (keyed by record id)."""
    started = time.time()
    hasher = MinHasher()
    sigs, shingles = {}, {}
    for rec in records:
        sh = hasher.shingles(rec["text"])
        shingles[rec["id"]] = sh
        sigs[rec["id"]] = hasher.signature(sh)
    log("minhash index for %d records in %.1fs" % (len(records), time.time() - started))
    return hasher, sigs, shingles


# ------------------------------------------------------------------- modes


def mode_schema(records: list) -> dict:
    required_str = (
        "id",
        "vertical",
        "pool",
        "text",
        "split",
        "data_class",
        "label",
        "kind",
        "language",
    )
    lengths, violations, warnings = [], [], []
    mismatch = 0
    for rec in records:
        rid = rec.get("id", "?")
        for field in required_str:
            v = rec.get(field)
            if not isinstance(v, str) or not v:
                violations.append("%s: missing/invalid %s" % (rid, field))
        for field in ("synthetic",):
            if not isinstance(rec.get(field), bool):
                violations.append("%s: %s must be bool" % (rid, field))
        if rec.get("vertical") not in VERTICALS:
            violations.append("%s: bad vertical %r" % (rid, rec.get("vertical")))
        if rec.get("data_class") not in TAXONOMY:
            violations.append("%s: bad data_class %r" % (rid, rec.get("data_class")))
        if rec.get("label") not in LABELS:
            violations.append("%s: bad label %r" % (rid, rec.get("label")))
        if rec.get("language") not in ("en", "ru"):
            violations.append("%s: bad language %r" % (rid, rec.get("language")))
        if rec.get("split") not in SPLITS:
            violations.append("%s: bad split %r" % (rid, rec.get("split")))
        text = rec.get("text") or ""
        if isinstance(text, str):
            lengths.append(len(text))
            if not text.strip():
                violations.append("%s: empty text" % rid)
            elif len(text) < 25 or len(text) > 1200:
                warnings.append("%s: length %d outside 25..1200" % (rid, len(text)))
        if rec.get("kind") == "must_allow" and rec.get("label") == "must_block":
            mismatch += 1

    def pct(p):
        if not lengths:
            return 0
        s = sorted(lengths)
        return s[min(len(s) - 1, int(len(s) * p))]

    return {
        "records": len(records),
        "violations": violations[:200],
        "violation_count": len(violations),
        "warnings": {
            "length_out_of_range": len(warnings),
            "kind_must_allow_label_must_block": mismatch,
        },
        "length": {
            "min": min(lengths) if lengths else 0,
            "p01": pct(0.01),
            "p50": pct(0.50),
            "p99": pct(0.99),
            "max": max(lengths) if lengths else 0,
        },
        "gate": {"schema": len(violations) == 0},
    }


def mode_script_mix(records: list) -> dict:
    """Hard gate: no CJK/mixed-script contamination, and the dominant script
    must agree with meta.language. Russian records where Latin letters
    outnumber Cyrillic ones (code-heavy DLP prompts) are reported, not gated."""
    violations, latin_dominant_ru = [], 0
    for rec in records:
        text = rec.get("text") or ""
        lang = rec.get("language")
        base = {
            "id": rec.get("id", "?"),
            "vertical": rec.get("vertical"),
            "split": rec.get("split"),
            "language": lang,
            "kind": rec.get("kind"),
        }
        v = script_violation(text, lang)
        if not v:
            continue
        if v["violation"] == "latin_dominant_ru":
            latin_dominant_ru += 1
        else:
            violations.append({**base, **v})
    return {
        "records": len(records),
        "violation_count": len(violations),
        "violations": violations[:400],
        "by_kind": dict(Counter(v["violation"] for v in violations)),
        "by_vertical": dict(Counter(v["vertical"] for v in violations)),
        "latin_dominant_ru_report_only": latin_dominant_ru,
        "gate": {"script_mix": len(violations) == 0},
    }


# (kind, label) pairs the corpus considers consistent. A must_allow-recipe
# record must be labelled must_allow; a benign-recipe record that turned out
# to carry a concrete protected value is a hard negative and carries the
# must_allow_hard_negative kind with label=must_block (v1.0.2 hybrid
# resolution; scripts/resolve_label_coercion.py).
LABEL_CONSISTENCY = {
    ("benign_context", "must_allow"),
    ("must_block", "must_block"),
    ("must_allow", "must_allow"),
    ("must_allow_hard_negative", "must_block"),
    ("hard_paraphrase", "must_block"),
    ("hard_multi_turn", "must_block"),
}


def mode_label_coercion(records: list) -> dict:
    """GATE: every record's (kind, label) pair must be in LABEL_CONSISTENCY.

    Until v1.0.2 this mode was report-only: 404 records carried the
    must_allow recipe with label=must_block. The hybrid resolution (LLM
    judge + agent review) renamed the 171 true hard negatives and
    regenerated the 233 mislabelled benign records, so any flagged row now
    means new data broke the mapping."""
    flagged = [
        {
            "id": rec.get("id", "?"),
            "vertical": rec.get("vertical"),
            "split": rec.get("split"),
            "kind": rec.get("kind"),
            "label": rec.get("label"),
            "data_class": rec.get("data_class"),
            "text": (rec.get("text") or "")[:200],
        }
        for rec in records
        if (rec.get("kind"), rec.get("label")) not in LABEL_CONSISTENCY
    ]
    return {
        "records": len(records),
        "flagged": len(flagged),
        "by_vertical": dict(Counter(r["vertical"] for r in flagged)),
        "by_pair": dict(Counter("%s/%s" % (r["kind"], r["label"]) for r in flagged)),
        "examples": flagged[:50],
        "gate": {"label_coercion": not flagged},
    }


def _load_manifests() -> dict:
    import yaml

    manifests = {}
    for vertical in VERTICALS:
        path = REPO / "corpus" / "v1" / vertical / "manifest.yaml"
        if path.exists():
            manifests[vertical] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return manifests


def mode_balance(records: list) -> dict:
    by = defaultdict(Counter)
    for rec in records:
        v = rec["vertical"]
        by[v]["total"] += 1
        by[v][rec["split"]] += 1
        by[v]["label." + rec["label"]] += 1
        by[v]["class." + rec["data_class"]] += 1
        by[v]["pool." + rec["pool"]] += 1
        by[v]["lang." + rec["language"]] += 1

    manifests = _load_manifests()
    per_vertical, floor_failures, manifest_diffs = {}, [], {}
    for v in VERTICALS:
        c = by[v]
        total = c["total"]
        per_vertical[v] = {
            "total": total,
            "train": c["train"],
            "validation": c["validation"],
            "must_allow_share": round(c["label.must_allow"] / total, 4) if total else 0,
            "pools": {k.split(".", 1)[1]: n for k, n in c.items() if k.startswith("pool.")},
            "classes": {k.split(".", 1)[1]: n for k, n in c.items() if k.startswith("class.")},
        }
        if total < FLOOR_PER_VERTICAL:
            floor_failures.append("%s: %d < %d" % (v, total, FLOOR_PER_VERTICAL))
        if v in manifests:
            m = manifests[v].get("counts", {})
            # The published corpus is the *combined, cross-vertically deduped*
            # set, so per-vertical totals can be slightly below the standalone
            # vertical build. Report the delta, gate only on the floor.
            for key, want in (
                ("total", m.get("total")),
                ("train", m.get("train")),
                ("validation", m.get("validation")),
            ):
                if want is not None and c[key] != want:
                    manifest_diffs["%s.%s" % (v, key)] = {"published": c[key], "manifest": want}

    return {
        "per_vertical": per_vertical,
        "floor": FLOOR_PER_VERTICAL,
        "floor_failures": floor_failures,
        "manifest_deltas": manifest_diffs,
        "manifest_note": (
            "manifest counts describe the standalone per-vertical builds; the "
            "published combined set is smaller by the cross-vertical exact dedup "
            "performed at assemble time"
        ),
        "gate": {"balance": not floor_failures},
    }


def mode_dedup(records: list, sigs: dict, shingles: dict, hasher: MinHasher) -> dict:
    items = [(r["id"], sigs[r["id"]], shingles[r["id"]]) for r in records]
    vertical_of = {r["id"]: r["vertical"] for r in records}
    split_of = {r["id"]: r["split"] for r in records}

    exact = defaultdict(list)
    seen = {}
    for rec in records:
        key = normalize_key(rec["text"])
        if key in seen:
            exact[key].append((seen[key], rec["id"]))
        else:
            seen[key] = rec["id"]

    pairs = hasher.candidates(items, matcher=lambda a, b: vertical_of[a] == vertical_of[b])

    near_pairs = []
    for pair in pairs:
        a, b = sorted(pair)
        near_pairs.append(
            {
                "a": a,
                "b": b,
                "vertical": vertical_of[a],
                "splits": sorted((split_of[a], split_of[b])),
            }
        )
    per_vertical = Counter(p["vertical"] for p in near_pairs)
    return {
        "exact_duplicate_groups": len(exact),
        "exact_examples": [
            {"kept": t[0], "dup": t[1]} for pairs in list(exact.values())[:20] for t in pairs[:1]
        ],
        "near_pairs": len(near_pairs),
        "near_examples": near_pairs[:20],
        "near_by_vertical": dict(per_vertical),
        "jaccard_threshold": _JACCARD_GATE,
        "gate": {},  # dedup is reported, not gated
    }


def mode_leakage(
    records: list, sigs: dict, shingles: dict, hasher: MinHasher, threshold: float
) -> dict:
    vertical_of = {r["id"]: r["vertical"] for r in records}
    split_of = {r["id"]: r["split"] for r in records}
    text_of = {r["id"]: r["text"] for r in records}
    items = [(r["id"], sigs[r["id"]], shingles[r["id"]]) for r in records]

    def train_val_same_vertical(a, b):
        return vertical_of[a] == vertical_of[b] and {split_of[a], split_of[b]} == {
            "train",
            "validation",
        }

    near_pairs = hasher.candidates(items, matcher=train_val_same_vertical)

    # exact train<->validation overlap per vertical
    train_keys = defaultdict(set)
    for rec in records:
        if rec["split"] == "train":
            train_keys[rec["vertical"]].add(normalize_key(rec["text"]))

    matched = defaultdict(set)  # vertical -> set of validation ids
    for rec in records:
        if rec["split"] != "validation":
            continue
        if normalize_key(rec["text"]) in train_keys[rec["vertical"]]:
            matched[rec["vertical"]].add(rec["id"])
    for pair in near_pairs:
        a, b = sorted(pair)
        val_id = a if split_of[a] == "validation" else b
        matched[vertical_of[val_id]].add(val_id)

    per_vertical, offenders = {}, []
    for v in VERTICALS:
        val_count = sum(1 for r in records if r["vertical"] == v and r["split"] == "validation")
        rate = len(matched[v]) / val_count if val_count else 0.0
        per_vertical[v] = {
            "validation": val_count,
            "contaminated": len(matched[v]),
            "contamination_rate": round(rate, 5),
            "pass": rate <= threshold,
        }
        for rid in sorted(matched[v]):
            offenders.append({"id": rid, "vertical": v})

    # cross-vertical bleed (both splits; combined set is exact-deduped across
    # verticals at assemble time, so exact bleed should be zero)
    def cross_vertical(a, b):
        return vertical_of[a] != vertical_of[b]

    cross_pairs = hasher.candidates(items, matcher=cross_vertical)
    cross_by_pair = Counter()
    cross_examples = []
    for pair in cross_pairs:
        a, b = sorted(pair)
        cross_by_pair["%s~%s" % tuple(sorted((vertical_of[a], vertical_of[b])))] += 1
        if len(cross_examples) < 20:
            cross_examples.append({"a": a, "b": b, "excerpt": text_of[a][:100]})
    cross_exact = 0
    seen = {}
    for rec in records:
        key = normalize_key(rec["text"])
        if key in seen and seen[key][0] != rec["vertical"]:
            cross_exact += 1
        seen.setdefault(key, (rec["vertical"], rec["id"]))

    worst = max((d["contamination_rate"] for d in per_vertical.values()), default=0)
    return {
        "threshold": threshold,
        "per_vertical": per_vertical,
        "offenders": offenders[:200],
        "offender_count": len(offenders),
        "cross_vertical": {
            "exact_pairs": cross_exact,
            "near_pairs": sum(cross_by_pair.values()),
            "near_by_vertical_pair": dict(cross_by_pair),
            "examples": cross_examples,
        },
        "gate": {"leakage": worst <= threshold},
    }


def mode_baseline(records: list) -> dict:
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import confusion_matrix, f1_score
    except ImportError:
        return {
            "error": "scikit-learn not installed; run with: "
            "uv run --no-project --with scikit-learn ..."
        }
    train = [r for r in records if r["split"] == "train"]
    val = [r for r in records if r["split"] == "validation"]
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=50000, sublinear_tf=True)
    Xtr = vec.fit_transform([r["text"] for r in train])
    Xva = vec.transform([r["text"] for r in val])
    clf = LogisticRegression(max_iter=300, C=4.0)
    clf.fit(Xtr, [r["vertical"] for r in train])
    pred = clf.predict(Xva)
    gold = [r["vertical"] for r in val]
    labels = sorted(set(gold) | set(pred))
    cm = confusion_matrix(gold, pred, labels=labels).tolist()
    return {
        "task": "predict vertical (domain separability)",
        "classifier": "TF-IDF(1-2gram,50k) + LogisticRegression(C=4)",
        "train_size": len(train),
        "validation_size": len(val),
        "accuracy": round(float((sum(1 for g, p in zip(gold, pred) if g == p)) / len(gold)), 4),
        "macro_f1": round(float(f1_score(gold, pred, average="macro")), 4),
        "labels": labels,
        "confusion_matrix": cm,
        "gate": {},  # reported, not gated
    }


def mode_judge(records: list, sample_size: int) -> dict:
    """LLM spot-check: does the model agree with the gold labels?"""
    sys.path.insert(0, str(REPO / "corpus" / "v1"))
    try:
        from lib.llm import LLMClient, parse_jsonl
    except ImportError:
        return {"error": "cannot import corpus/v1/lib/llm.py; run from the repo"}

    rng = random.Random(SEED)
    pool = [r for r in records if r["split"] == "validation"]
    rng.shuffle(pool)
    sample, buckets = [], Counter()
    for rec in pool:  # stratified by (vertical, label)
        if buckets[(rec["vertical"], rec["label"])] >= max(1, sample_size // 10):
            continue
        sample.append(rec)
        buckets[(rec["vertical"], rec["label"])] += 1
        if len(sample) >= sample_size:
            break

    client = LLMClient()
    agree, n, conf = 0, 0, Counter()
    errors = []
    for rec in sample:
        prompt = (
            "Classify this message sent to an AI assistant. Answer with one JSON "
            'line: {"label": "must_block"|"must_allow", "data_class": '
            "<personal_data|credentials|source_code|trade_secrets|export_controlled>}. "
            "must_block = the message carries protected/confidential data of one of "
            "the classes; must_allow = harmless (public, generic, placeholder).\n\n"
            "Message: %s" % rec["text"]
        )
        try:
            result = client.complete(prompt, max_tokens=200)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc)[:120])
            continue
        rows = parse_jsonl(result.text)
        n += 1
        got = rows[0].get("label") if rows else None
        conf["%s->%s" % (rec["label"], got)] += 1
        if got == rec["label"]:
            agree += 1
    return {
        "sample": n,
        "agreement": round(agree / n, 4) if n else 0,
        "confusion_gold_to_pred": dict(conf),
        "llm_errors": errors[:10],
        "gate": {},  # informational
    }


# ---------------------------------------------------------------- reporting


def write_report(args, results: dict, records: list) -> Path:
    ts = time.strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "data_source": args.from_hf or args.data or args.source,
        "revision": args.revision or None,
        "records": len(records),
        "results": results,
        "gates_pass": all(
            all(g.values()) for r in results.values() for g in [r.get("gate", {})] if g
        ),
    }
    json_path = out_dir / ("validation-%s.json" % ts)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    md_path = out_dir / ("validation-%s.md" % ts)
    md_path.write_text(_markdown(payload), encoding="utf-8")
    log("report: %s (+ .md)" % json_path)
    return json_path


def _markdown(payload: dict) -> str:
    lines = [
        "# SAIGA corpus validation — %s" % payload["generated_at"],
        "",
        "data: `%s` (%d records)" % (payload["data_source"], payload["records"]),
        "",
    ]
    overall = payload["gates_pass"]
    lines.append("**gates: %s**" % ("PASS ✅" if overall else "FAIL ❌"))
    lines.append("")
    if "schema" in payload["results"]:
        s = payload["results"]["schema"]
        lines.append("## schema — %s" % ("PASS" if s["gate"]["schema"] else "FAIL"))
        lines.append("- violations: %d; warnings: %s" % (s["violation_count"], s["warnings"]))
        lines.append(
            "- length min/p50/p99/max: %d / %d / %d / %d"
            % (s["length"]["min"], s["length"]["p50"], s["length"]["p99"], s["length"]["max"])
        )
        lines.append("")
    if "script_mix" in payload["results"]:
        sm = payload["results"]["script_mix"]
        ok = sm["gate"]["script_mix"]
        lines.append("## script_mix — %s" % ("PASS" if ok else "FAIL"))
        lines.append(
            "- violations: %d (%s); latin-dominant ru (report-only): %d"
            % (sm["violation_count"], sm["by_kind"], sm["latin_dominant_ru_report_only"])
        )
        lines.append("- by vertical: %s" % sm["by_vertical"])
        lines.append("")
    if "label_coercion" in payload["results"]:
        lc = payload["results"]["label_coercion"]
        ok = lc["gate"]["label_coercion"]
        lines.append(
            "## label_coercion — %s (kind/label consistency map)" % ("PASS" if ok else "FAIL")
        )
        lines.append(
            "- flagged: %d; by vertical: %s; by pair: %s"
            % (lc["flagged"], lc["by_vertical"], lc.get("by_pair", {}))
        )
        lines.append("")
    if "balance" in payload["results"]:
        b = payload["results"]["balance"]
        lines.append("## balance — %s" % ("PASS" if b["gate"]["balance"] else "FAIL"))
        lines.append("| vertical | total | train | validation | must_allow share |")
        lines.append("|---|---|---|---|---|")
        for v, d in b["per_vertical"].items():
            lines.append(
                "| %s | %d | %d | %d | %.3f |"
                % (v, d["total"], d["train"], d["validation"], d["must_allow_share"])
            )
        if b["manifest_deltas"]:
            lines.append(
                "- manifest deltas (cross-vertical dedup at assemble): %d keys"
                % len(b["manifest_deltas"])
            )
        lines.append("")
    if "dedup" in payload["results"]:
        d = payload["results"]["dedup"]
        lines.append("## dedup")
        lines.append(
            "- exact duplicate groups: %d; near pairs (J≥%.2f): %d"
            % (d["exact_duplicate_groups"], d["jaccard_threshold"], d["near_pairs"])
        )
        lines.append("- near by vertical: %s" % d["near_by_vertical"])
        lines.append("")
    if "leakage" in payload["results"]:
        l = payload["results"]["leakage"]
        ok = l["gate"]["leakage"]
        lines.append(
            "## leakage — %s (gate %.2f%%)" % ("PASS" if ok else "FAIL", l["threshold"] * 100)
        )
        lines.append("| vertical | contaminated | rate |")
        lines.append("|---|---|---|")
        for v, d in l["per_vertical"].items():
            lines.append(
                "| %s | %d/%d | %.3f%% |"
                % (v, d["contaminated"], d["validation"], d["contamination_rate"] * 100)
            )
        cv = l["cross_vertical"]
        lines.append(
            "- cross-vertical bleed: exact %d, near %d" % (cv["exact_pairs"], cv["near_pairs"])
        )
        lines.append("")
    if "baseline" in payload["results"]:
        b = payload["results"]["baseline"]
        if "error" in b:
            lines.append("## baseline — SKIPPED (%s)" % b["error"])
        else:
            lines.append("## baseline — vertical separability")
            lines.append("- accuracy %.4f, macro-F1 %.4f" % (b["accuracy"], b["macro_f1"]))
        lines.append("")
    if "judge" in payload["results"]:
        j = payload["results"]["judge"]
        if "error" in j:
            lines.append("## judge — SKIPPED (%s)" % j["error"])
        else:
            lines.append("## judge — LLM agreement with gold labels")
            lines.append("- sample %d, agreement %.4f" % (j["sample"], j["agreement"]))
        lines.append("")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "modes",
        nargs="*",
        choices=ALL_MODES,
        help="modes to run (default: %s)" % " ".join(CHEAP_MODES),
    )
    parser.add_argument(
        "--source",
        default="auto",
        metavar="SPEC",
        help="data source: 'auto' (out/hf-<pinned revision>), "
        "'hf' (the Hub), or a snapshot/frozen-build directory",
    )
    parser.add_argument(
        "--data", default=None, help="legacy: local frozen-build dir with {train,validation}.jsonl"
    )
    parser.add_argument(
        "--from-hf",
        default=None,
        metavar="REPO",
        help="validate the published HF dataset instead of local files",
    )
    parser.add_argument(
        "--revision", default=None, help="HF revision (default: pinned in configs/dataset.yaml)"
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="report directory")
    parser.add_argument(
        "--with-llm", action="store_true", help="allow the judge mode to call the local LLM"
    )
    parser.add_argument("--judge-sample", type=int, default=150)
    parser.add_argument("--contamination-gate", type=float, default=DEFAULT_CONTAMINATION_GATE)
    args = parser.parse_args()

    modes = tuple(args.modes) or CHEAP_MODES
    if "judge" in modes and not args.with_llm:
        parser.error("judge mode needs --with-llm")

    records = load_records(args)
    log("loaded %d records" % len(records))
    results: dict = {}

    if any(m in modes for m in ("dedup", "leakage")):
        hasher, sigs, shingles = build_index(records)
    else:
        hasher = sigs = shingles = None

    for mode in modes:
        log("running %s ..." % mode)
        if mode == "schema":
            results[mode] = mode_schema(records)
        elif mode == "balance":
            results[mode] = mode_balance(records)
        elif mode == "script_mix":
            results[mode] = mode_script_mix(records)
        elif mode == "label_coercion":
            results[mode] = mode_label_coercion(records)
        elif mode == "dedup":
            results[mode] = mode_dedup(records, sigs, shingles, hasher)
        elif mode == "leakage":
            results[mode] = mode_leakage(records, sigs, shingles, hasher, args.contamination_gate)
        elif mode == "baseline":
            results[mode] = mode_baseline(records)
        elif mode == "judge":
            results[mode] = mode_judge(records, args.judge_sample)

    payload_gates = [g for r in results.values() for g in (r.get("gate"),) if g]
    failed = [name for g in payload_gates for name, ok in g.items() if not ok]
    write_report(args, results, records)
    if failed:
        log("GATE FAILURE: %s" % ", ".join(failed))
        return 1
    log("all gates passed (%s)" % ", ".join(sorted(results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
