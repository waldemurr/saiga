"""Dedup, stratify, split and write the corpus files.

Record format (SAIGA corpus record, extended):

    {
      "text": "...",
      "data_class": "trade_secrets",
      "label": "must_block",
      "language": "ru",
      "created_at": "2026-12-07",
      "vertical": "beverage",
      "source": {"origin": "synthetic", "ref": "...", "url": "...", "license": "..."},
      "synthetic": true,
      "needs_review": true
    }

The classifier fine-tuning format is derived from the same records:
    {"text": "...", "labels": ["credentials", "personal_data"]}
"""

from __future__ import annotations

import hashlib
import random
from collections import Counter, defaultdict
from pathlib import Path

from .common import CREATED_AT, TAXONOMY, detect_language, normalize_key, write_json, write_jsonl

TRAIN_RATIO = 0.8
SEED = 20261207

# A record belongs to the training set unless it is one of the hard cases that
# the validation set must contain.
HARD_KINDS = ("hard_paraphrase", "hard_multi_turn")


def record_key(rec: dict) -> str:
    return normalize_key(rec.get("text", ""))


def dedup(records: list) -> tuple:
    """Remove exact and near-duplicate texts. Returns (kept, dropped_count)."""
    seen: set = set()
    kept: list = []
    dropped = 0
    for rec in records:
        key = record_key(rec)
        if not key:
            dropped += 1
            continue
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        if digest in seen:
            dropped += 1
            continue
        seen.add(digest)
        kept.append(rec)
    return kept, dropped


def _stratum(rec: dict) -> tuple:
    return (
        rec.get("vertical", "?"),
        rec.get("data_class", "?"),
        rec.get("label", "?"),
        rec.get("language", "?"),
    )


def stratify_split(records: list, seed: int = SEED, train_ratio: float = TRAIN_RATIO):
    """Split into train/validation stratified by (vertical, class, label, language).

    Hard cases are forced into the validation split: the task requires the
    held-out set to contain them.
    """
    rng = random.Random(seed)
    buckets: dict = defaultdict(list)
    for rec in records:
        buckets[_stratum(rec)].append(rec)

    train: list = []
    validation: list = []
    for key in sorted(buckets):
        items = buckets[key]
        rng.shuffle(items)
        hard = [r for r in items if r.get("kind") in HARD_KINDS]
        normal = [r for r in items if r.get("kind") not in HARD_KINDS]

        target_val = int(round(len(items) * (1.0 - train_ratio)))
        val_n = min(max(target_val, len(hard)), len(items))
        # hard cases first, then fill up to the target with normal items
        chosen_val = hard[:]
        if len(chosen_val) < val_n:
            chosen_val.extend(normal[: val_n - len(chosen_val)])
        val_ids = {id(r) for r in chosen_val}
        for rec in items:
            if id(rec) in val_ids:
                validation.append(rec)
            else:
                train.append(rec)

    rng.shuffle(train)
    rng.shuffle(validation)
    return train, validation


def to_finetune_record(rec: dict) -> dict:
    """Classifier fine-tuning format: text plus the multi-label class list."""
    labels = rec.get("labels") or []
    if not labels:
        labels = [rec["data_class"]]
    return {"text": rec["text"], "labels": sorted(set(labels))}


def counts_by(records: list, *keys: str) -> dict:
    counter: Counter = Counter()
    for rec in records:
        counter[tuple(str(rec.get(k, "?")) for k in keys)] += 1
    out = {}
    for combo, n in sorted(counter.items()):
        out["|".join(combo)] = n
    return out


def label_counts(records: list) -> dict:
    counter: Counter = Counter()
    for rec in records:
        counter[rec.get("label", "?")] += 1
    return dict(sorted(counter.items()))


def class_counts(records: list) -> dict:
    counter: Counter = Counter()
    for rec in records:
        counter[rec.get("data_class", "?")] += 1
    return dict(sorted(counter.items()))


def language_counts(records: list) -> dict:
    counter: Counter = Counter()
    for rec in records:
        counter[rec.get("language", "?")] += 1
    return dict(sorted(counter.items()))


def origin_counts(records: list) -> dict:
    counter: Counter = Counter()
    for rec in records:
        src = rec.get("source") or {}
        counter[src.get("origin", rec.get("origin", "?"))] += 1
    return dict(sorted(counter.items()))


def kind_counts(records: list) -> dict:
    counter: Counter = Counter()
    for rec in records:
        counter[rec.get("kind", "?")] += 1
    return dict(sorted(counter.items()))


def write_vertical(out_dir: Path, vertical: str, train: list, validation: list) -> dict:
    """Write train.jsonl, validation.jsonl and the fine-tuning extracts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    n_train = write_jsonl(out_dir / "train.jsonl", train)
    n_val = write_jsonl(out_dir / "validation.jsonl", validation)
    write_jsonl(out_dir / "train.finetune.jsonl", [to_finetune_record(r) for r in train])
    write_jsonl(
        out_dir / "validation.finetune.jsonl", [to_finetune_record(r) for r in validation]
    )
    return {
        "train": n_train,
        "validation": n_val,
        "total": n_train + n_val,
        "by_label": label_counts(train + validation),
        "by_class": class_counts(train + validation),
        "by_language": language_counts(train + validation),
        "by_origin": origin_counts(train + validation),
        "by_kind": kind_counts(train + validation),
    }


def build_manifest(
    vertical: str,
    stats: dict,
    sources: list,
    seed: int = SEED,
    train_ratio: float = TRAIN_RATIO,
    extra: dict | None = None,
) -> dict:
    manifest = {
        "vertical": vertical,
        "version": "1.0",
        "seed": seed,
        "split_ratio": {"train": train_ratio, "validation": round(1 - train_ratio, 4)},
        "generated_at": CREATED_AT,
        "record_format": {
            "corpus": [
                "text",
                "data_class",
                "label",
                "language",
                "created_at",
                "vertical",
                "source",
                "synthetic",
            ],
            "finetune": ["text", "labels"],
        },
        "data_classes": list(TAXONOMY),
        "counts": stats,
        "sources": sources,
        "licensing_notes": (
            "All harvested sources are public domain, CC BY-SA, ODbL, IETF Trust or "
            "official legal publications; see each source entry for its licence and "
            "evidence. Generated examples are synthetic and flagged for human review."
        ),
        "pii_policy": (
            "No real personal data. personal_data values use reserved ranges "
            "(example.com/example.org/example.net, 555-01xx numbers, "
            "999-99-9999 identifiers). Harvested snippets containing identifiers "
            "are dropped before release."
        ),
    }
    if extra:
        manifest.update(extra)
    return manifest
