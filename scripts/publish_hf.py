#!/usr/bin/env python3
"""Publish the frozen SAIGA corpus v1 to the Hugging Face Hub (local only).

Normalizes the frozen build to the unified schema

    id, vertical, pool, text, meta (JSON string), split

into a single parquet (one HF split named `train`, rows filtered by the
`split` column), fills the dataset card placeholders, uploads both and pins
the resulting revision in configs/dataset.yaml.

Idempotent: the run hashes the parquet and the card and skips upload when
the Hub already holds identical files. Pass --force to re-upload regardless.

The repo is created public with license CC-BY-4.0 (data is cleared for
release). Publishing stays local: `make publish` sources HF_TOKEN from the
environment or .env. No token belongs in CI; when automation is needed,
switch to HF Trusted Publishers (OIDC).

Usage:

  python scripts/publish_hf.py [--dry-run] [--force] [--private]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from validate import MinHasher, load_local, normalize_key  # noqa: E402

DEFAULT_DATA = REPO / "corpus" / "v1" / "all"
CARD = REPO / "corpus" / "v1" / "DATASET_CARD.md"
DATASET_CONFIG = REPO / "configs" / "dataset.yaml"
STAGING = REPO / "reports" / "hf-staging"
DEFAULT_REPO = "waldemurr/saiga-corpus"


def log(msg: str) -> None:
    print("[publish] %s" % msg, flush=True)


def _load_env() -> None:
    env_file = REPO / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def decontaminate(records: list) -> tuple:
    """Drop validation rows that leak from the train split (v1.0.1-style view).

    Drops a validation row when it (a) exactly matches ANY train row's dedup
    key (same or different vertical -- the combined build only dedups within
    a split), or (b) is a near-duplicate (minhash LSH, Jaccard >= 0.80) of a
    same-vertical train row. Frozen build files are never touched; this only
    filters the rows handed to the uploader.
    """
    train_keys = set()
    for rec in records:
        if rec["split"] == "train":
            train_keys.add(normalize_key(rec["text"]))

    hasher = MinHasher()
    items = []
    for rec in records:
        sh = hasher.shingles(rec["text"])
        items.append((rec["id"], hasher.signature(sh), sh))
    id2rec = {rec["id"]: rec for rec in records}
    vertical_of = {rec["id"]: rec["vertical"] for rec in records}
    split_of = {rec["id"]: rec["split"] for rec in records}

    def same_vert_train_val(a, b):
        return vertical_of[a] == vertical_of[b] and {split_of[a], split_of[b]} == {
            "train",
            "validation",
        }

    bad = set()
    for rec in records:
        if rec["split"] == "validation" and normalize_key(rec["text"]) in train_keys:
            bad.add(rec["id"])
    for pair in hasher.candidates(items, matcher=same_vert_train_val):
        for key in pair:
            if split_of[key] == "validation":
                bad.add(key)

    kept = [rec for rec in records if rec["id"] not in bad]
    dropped = [id2rec[key] for key in sorted(bad)]
    return kept, dropped


def dataset_config() -> dict:
    import yaml

    if DATASET_CONFIG.exists():
        return yaml.safe_load(DATASET_CONFIG.read_text(encoding="utf-8")) or {}
    return {}


def _git_blob_sha(data: bytes) -> str:
    """SHA the Hub reports for small (non-LFS) files."""
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def build_rows(records: list) -> list:
    rows = []
    for rec in records:
        # original record fields (minus the promoted columns) travel as JSON
        meta = {
            k: rec[k] for k in sorted(rec) if k not in ("text", "vertical", "id", "pool", "split")
        }
        rows.append(
            {
                "id": rec["id"],
                "vertical": rec["vertical"],
                "pool": rec["pool"],
                "text": rec["text"],
                "meta": json.dumps(meta, ensure_ascii=False, sort_keys=True),
                "split": rec["split"],
            }
        )
    rows.sort(key=lambda r: r["id"])  # deterministic bytes -> stable content hash
    return rows


def latest_validation_report() -> dict:
    reports = sorted((REPO / "reports").glob("validation-*.json"))
    if not reports:
        return {}
    try:
        return json.loads(reports[-1].read_text(encoding="utf-8"))
    except Exception:
        return {}


def fill_card(rows: list, decontamination_note: str = "") -> bytes:
    total = len(rows)
    per_vert, pools = {}, {}
    hard_neg = 0
    synth = 0
    ru = 0
    allow = 0
    for r in rows:
        per_vert[r["vertical"]] = per_vert.get(r["vertical"], 0) + 1
        pools[r["pool"]] = pools.get(r["pool"], 0) + 1
        meta = json.loads(r["meta"])
        hard_neg += meta.get("kind") == "must_allow_hard_negative"
        synth += bool(meta.get("synthetic"))
        ru += meta.get("language") == "ru"
        allow += meta.get("label") == "must_allow"
    names = {
        "beverage": "beverage manufacturer",
        "food": "food / consumer goods",
        "metallurgy": "metallurgy (steel & metals)",
        "bank": "bank (retail + corporate)",
        "it": "IT enterprise / SaaS",
    }
    vert_rows = []
    for v in ("beverage", "food", "metallurgy", "bank", "it"):
        n = per_vert.get(v, 0)
        vert_rows.append("| %s | %s | %d | — | — |" % (v, names[v], n))
    # fill train/validation per vertical from the rows themselves
    vert_rows = []
    for v in ("beverage", "food", "metallurgy", "bank", "it"):
        tr = sum(1 for r in rows if r["vertical"] == v and r["split"] == "train")
        va = sum(1 for r in rows if r["vertical"] == v and r["split"] == "validation")
        vert_rows.append("| %s | %s | %d | %d | %d |" % (v, names[v], tr + va, tr, va))
    pool_rows = [
        "| `%s` | %d | %s |" % (p, n, _pool_desc(p))
        for p, n in sorted(pools.items(), key=lambda kv: -kv[1])
    ]

    val = latest_validation_report().get("results", {})
    leak = val.get("leakage", {}).get("per_vertical", {})
    leak_exact = leak_near = 0
    leak_cells = []
    for v, d in leak.items():
        leak_cells.append(
            "%s %.3f%% (%d/%d)"
            % (v, d["contamination_rate"] * 100, d["contaminated"], d["validation"])
        )
    if "leakage" in val:
        cv = val["leakage"]["cross_vertical"]
        leak_exact = cv["exact_pairs"]
        leak_near = cv["near_pairs"]
    leakage_summary = (
        "- train↔validation contamination per vertical (exact + near-dup, J≥0.8):\n"
        "  " + "; ".join(leak_cells)
        if leak_cells
        else "- leakage not yet measured locally"
    )

    card = CARD.read_text(encoding="utf-8")
    fill = {
        "{{TOTAL_ROWS}}": "{:,}".format(total),
        "{{TRAIN_ROWS}}": "{:,}".format(sum(1 for r in rows if r["split"] == "train")),
        "{{VALIDATION_ROWS}}": "{:,}".format(sum(1 for r in rows if r["split"] == "validation")),
        "{{GENERATED_AT}}": json.loads(rows[0]["meta"]).get("created_at", "2026-12-07"),
        "{{VERTICAL_TABLE}}": "\n".join(vert_rows),
        "{{POOL_TABLE}}": "\n".join(pool_rows),
        "{{HARD_NEGATIVE_COUNT}}": "{:,}".format(hard_neg),
        "{{SYNTH_SHARE}}": "%.1f" % (100.0 * synth / total),
        "{{RU_SHARE}}": "%.0f" % (100.0 * ru / total),
        "{{ALLOW_SHARE}}": "%.0f" % (100.0 * allow / total),
        "{{LEAKAGE_SUMMARY}}": leakage_summary,
        "{{LEAKAGE_EXACT}}": str(leak_exact),
        "{{LEAKAGE_PER_VERTICAL}}": "; ".join(leak_cells) or "not yet measured",
        "{{SCHEMA_VIOLATIONS}}": str(val.get("schema", {}).get("violation_count", "n/a")),
        "{{BASELINE_ACCURACY}}": str(val.get("baseline", {}).get("accuracy", "n/a")),
        "{{DECONTAMINATION_NOTE}}": decontamination_note,
    }
    for key, value in fill.items():
        card = card.replace(key, value)
    return card.encode("utf-8")


def _pool_desc(pool: str) -> str:
    return {
        "real.benign_context": "harvested public regulatory/technical sentences (benign)",
        "synth.must_block": "generated prompts embedding a concrete protected value",
        "synth.must_allow": "generated near-miss benign prompts",
        "synth.must_allow_hard_negative": "benign-recipe prompts that turned out to carry a protected value (label must_block)",
        "synth.hard_paraphrase": "disclosure without the obvious domain keywords",
        "synth.hard_multi_turn": "value split across conversation turns",
    }.get(pool, "generated records")


def write_parquet(rows: list, path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = pa.schema(
        [
            ("id", pa.string()),
            ("vertical", pa.string()),
            ("pool", pa.string()),
            ("text", pa.string()),
            ("meta", pa.string()),
            ("split", pa.string()),
        ]
    )
    table = pa.table(
        {
            "id": [r["id"] for r in rows],
            "vertical": [r["vertical"] for r in rows],
            "pool": [r["pool"] for r in rows],
            "text": [r["text"] for r in rows],
            "meta": [r["meta"] for r in rows],
            "split": [r["split"] for r in rows],
        },
        schema=schema,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path, compression="zstd")


def pin_revision(revision: str, tag: str | None = None) -> None:
    """Pin the uploaded revision: `revision` keeps the tag when one was made,
    `commit_sha` always records the resolved commit."""
    import yaml

    cfg = dataset_config()
    cfg["revision"] = tag or revision
    cfg["commit_sha"] = revision
    DATASET_CONFIG.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )


def main() -> int:
    _load_env()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", default=dataset_config().get("repo", DEFAULT_REPO))
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument(
        "--force",
        action="store_true",
        help="upload even when the Hub already holds identical files",
    )
    parser.add_argument(
        "--private",
        action="store_true",
        help="keep the dataset private (default: public, CC-BY-4.0)",
    )
    parser.add_argument(
        "--decontaminate",
        action="store_true",
        help="drop validation rows that near/exact-match the train "
        "split before upload (publish-side view; the frozen "
        "build on disk is never modified)",
    )
    parser.add_argument(
        "--tag",
        default=None,
        metavar="TAG",
        help="create a git tag on the dataset repo pointing at "
        "the uploaded revision (e.g. v1.0.1)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="build parquet + card locally and stop before upload"
    )
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN", "")
    if not token and not args.dry_run:
        log("HF_TOKEN missing (env or .env); cannot publish")
        return 2

    started = time.time()
    records = load_local(Path(args.data))
    decontamination_note = ""
    if args.decontaminate:
        log("decontaminating validation split against train ...")
        records, dropped = decontaminate(records)
        by_vert = Counter(d["vertical"] for d in dropped)
        decontamination_note = (
            "- This upload is decontaminated: %d validation rows that exact- or "
            "near-matched (Jaccard >= 0.8) the train split were dropped at the "
            "publish boundary (%s). The frozen build itself is unchanged."
            % (len(dropped), ", ".join("%s %d" % kv for kv in sorted(by_vert.items())))
        )
        log("dropped %d leaking validation rows %s" % (len(dropped), dict(by_vert)))
    rows = build_rows(records)
    parquet_path = STAGING / "data" / "train.parquet"
    write_parquet(rows, parquet_path)
    card_bytes = fill_card(rows, decontamination_note)
    card_path = STAGING / "README.md"
    card_path.parent.mkdir(parents=True, exist_ok=True)
    card_path.write_bytes(card_bytes)

    parquet_sha = hashlib.sha256(parquet_path.read_bytes()).hexdigest()
    card_sha = _git_blob_sha(card_bytes)
    log(
        "rows=%d parquet=%.1fMiB sha=%s card=%dB"
        % (len(rows), parquet_path.stat().st_size / 2**20, parquet_sha[:12], len(card_bytes))
    )
    log("staged: %s, %s" % (parquet_path, card_path))

    if args.dry_run:
        log("dry run, stopping before upload")
        return 0

    from huggingface_hub import HfApi

    api = HfApi(token=token)
    me = api.whoami()
    log("authenticated as %s" % me.get("name"))

    api.create_repo(repo_id=args.repo, repo_type="dataset", private=args.private, exist_ok=True)

    # Idempotency: skip files the Hub already holds byte-identically.
    remote = {
        f.rfilename: f
        for f in api.repo_info(repo_id=args.repo, repo_type="dataset", files_metadata=True).siblings
    }
    pending = []
    info = remote.get("data/train.parquet")
    if info is None or not (getattr(info, "lfs", None) and info.lfs.sha256 == parquet_sha):
        pending.append(("data/train.parquet", str(parquet_path)))
    elif args.force:
        log("--force: re-uploading unchanged parquet")
        pending.append(("data/train.parquet", str(parquet_path)))
    else:
        log("parquet already identical on the Hub, skipping")
    info = remote.get("README.md")
    if info is None or getattr(info, "sha", None) != card_sha:
        pending.append(("README.md", str(card_path)))
    elif args.force:
        log("--force: re-uploading unchanged card")
        pending.append(("README.md", str(card_path)))
    else:
        log("card already identical on the Hub, skipping")

    for remote_name, local_path in pending:
        log("uploading %s ..." % remote_name)
        api.upload_file(
            path_or_fileobj=local_path,
            path_in_repo=remote_name,
            repo_id=args.repo,
            repo_type="dataset",
        )
    if not pending:
        log("nothing to upload -- dataset already up to date (use --force to re-upload)")

    revision = api.repo_info(repo_id=args.repo, repo_type="dataset").sha
    pin_revision(revision, args.tag)
    if args.tag:
        refs = api.list_repo_refs(repo_id=args.repo, repo_type="dataset")
        if any(t.name == args.tag for t in refs.tags):
            log("tag %s already exists on the repo; leaving it untouched" % args.tag)
        else:
            api.create_tag(repo_id=args.repo, repo_type="dataset", tag=args.tag, revision=revision)
            log("tagged: %s -> %s" % (args.tag, revision))
    url = "https://huggingface.co/datasets/%s" % args.repo
    log("published: %s (private=%s)" % (url, args.private))
    log("revision:   %s" % revision)
    log("pinned revision into %s (%.1fs total)" % (DATASET_CONFIG, time.time() - started))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
