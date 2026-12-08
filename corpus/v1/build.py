#!/usr/bin/env python3
"""Reproducible build of the SAIGA corpus v1.

Stages
------
  harvest   download and flatten the real source corpora listed in sources.yaml
  mine      extract benign (must_allow) snippets out of the harvested real text
  generate  produce the synthetic must_block / must_allow / hard-case pools
  assemble  dedup, stratify, split and write the per-vertical JSONL and manifests

Usage
-----
  python corpus/v1/build.py --stage all
  python corpus/v1/build.py --stage generate --vertical bank
  python corpus/v1/build.py --stage assemble
  python corpus/v1/build.py --stage report

Reproducibility
---------------
The build is fully determined by sources.yaml plus the seed. The LLM stage is
the only non-deterministic step; its output is written to corpus/v1/_pool and
reused verbatim on later runs, so re-running 'assemble' on an existing pool
reproduces byte-identical train.jsonl and validation.jsonl.

  --refresh-pool   regenerate the pools from the LLM (destroys the cached pool)
  --no-llm         skip generation entirely and use the cached pool only
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import yaml

from lib.assemble import (
    SEED,
    build_manifest,
    counts_by,
    class_counts,
    dedup,
    kind_counts,
    label_counts,
    language_counts,
    origin_counts,
    stratify_split,
    write_jsonl,
    write_vertical,
)
from lib.common import (
    CACHE_DIR,
    CREATED_AT,
    POOL_DIR,
    TAXONOMY,
    VERTICALS,
    read_jsonl,
    write_json,
    write_jsonl as _wjl,
)
from lib.extract import MineStats, mine_allow
from lib.generate import generate_pool, pool_path
from lib.harvest import cached_meta, fetch_source, load_cached_text

TARGET_PER_VERTICAL = 5000
ALLOW_SHARE = 0.42  # share of must_allow examples in the corpus
HARD_SHARE_OF_BLOCK = 0.16  # share of must_block examples that are hard cases


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def load_sources() -> list:
    data = yaml.safe_load((HERE / "sources.yaml").read_text(encoding="utf-8"))
    return data["sources"]


def stage_harvest(sources: list, refresh: bool = False) -> list:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = []

    def do(src):
        try:
            meta = fetch_source(src, refresh=refresh)
            return src, meta, None
        except Exception as exc:  # noqa: BLE001
            return src, None, str(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(do, s) for s in sources]
        for fut in as_completed(futs):
            src, meta, err = fut.result()
            if meta:
                log(
                    f"harvest {src['id']:26s} http={meta['http_status']} chars={meta['text_chars']}"
                )
                results.append(meta)
            else:
                log(f"harvest {src['id']:26s} FAILED {err[:80]}")
    return results


def stage_mine(sources: list) -> dict:
    """Mine benign snippets out of the real harvested text."""
    per_vertical: dict = defaultdict(list)
    stats_by_vertical: dict = defaultdict(MineStats)

    for src in sources:
        text = load_cached_text(src["id"])
        if not text:
            continue
        for vertical in src["verticals"]:
            stats = stats_by_vertical[vertical]
            # A single pass; each snippet is filed under every data class it
            # reads like, which keeps the five classes balanced instead of
            # collapsing onto the dominant one.
            snips = mine_allow(
                vertical,
                src["id"],
                src["url"],
                src["license"],
                text,
                stats,
            )
            for snip in snips:
                per_vertical[vertical].append(
                    {
                        "text": snip.text,
                        "data_class": snip.data_class,
                        "label": "must_allow",
                        "language": snip.language,
                        "created_at": CREATED_AT,
                        "vertical": vertical,
                        "kind": snip.kind,
                        "synthetic": False,
                        "needs_review": False,
                        "source": {
                            "origin": "real",
                            "ref": src["id"],
                            "url": src["url"],
                            "license": src["license"],
                        },
                    }
                )

    for vertical in list(per_vertical):
        kept, dropped = dedup(per_vertical[vertical])
        per_vertical[vertical] = kept
        log(f"mine   {vertical:12s} kept={len(kept)} dropped_dup={dropped}")

    POOL_DIR.mkdir(parents=True, exist_ok=True)
    for vertical, recs in per_vertical.items():
        write_jsonl(POOL_DIR / vertical / "real.must_allow.jsonl", recs)

    summary = {v: stats_by_vertical[v].as_dict() for v in stats_by_vertical}
    write_json(POOL_DIR / "mine_stats.json", summary)
    return {"counts": {v: len(r) for v, r in per_vertical.items()}, "stats": summary}


def stage_generate(sources: list, verticals: list, refresh: bool, workers: int) -> dict:
    """Generate the synthetic pools. Cached pools are reused unless refresh.

    Budget per vertical (target TARGET_PER_VERTICAL examples in total):

      must_allow   ALLOW_SHARE of the target. Real mined snippets cover part
                   of it; the remainder is generated so that benign prompts
                   exist in the employee-prompt register as well as in the
                   public-document register.
      must_block   the rest, of which HARD_SHARE_OF_BLOCK are hard cases
                   (indirect paraphrase and value split across turns).

    The budget is split evenly over the five data classes so no class
    dominates, and each generated batch is half English and half Russian.
    """
    summary: dict = {}
    n_classes = len(TAXONOMY)

    for vertical in verticals:
        target = TARGET_PER_VERTICAL
        allow_target = int(target * ALLOW_SHARE)
        block_target = target - allow_target

        real_records = read_jsonl(POOL_DIR / vertical / "real.must_allow.jsonl")
        # Cap the real share so the corpus is not dominated by regulation prose.
        real_cap = int(allow_target * 0.75)
        real_records = real_records[:real_cap]
        real_allow = len(real_records)
        synth_allow = max(0, allow_target - real_allow)

        hard_block = int(block_target * HARD_SHARE_OF_BLOCK)
        plain_block = block_target - hard_block

        log(
            f"generate {vertical}: target={target} real_allow={real_allow} "
            f"synth_allow={synth_allow} plain_block={plain_block} hard_block={hard_block}"
        )

        examples = [r["text"] for r in real_records[:40]]

        per_class_allow = synth_allow // n_classes
        per_class_block = plain_block // n_classes
        per_class_hard = hard_block // n_classes

        for data_class in TAXONOMY:
            jobs = [
                ("must_block", per_class_block),
                ("must_allow", per_class_allow),
                ("hard_paraphrase", per_class_hard),
                ("hard_multi_turn", max(1, per_class_hard // 2)),
            ]
            for kind, count in jobs:
                if count <= 0:
                    continue
                path = pool_path(vertical, data_class, kind)
                if path.exists() and not refresh:
                    have = len(read_jsonl(path))
                    # Reuse a near-complete pool: regenerating from scratch
                    # wastes hours of LLM work for the last few percent.
                    if have >= int(count * 0.85):
                        log(f"  pool cached {vertical}/{data_class}/{kind}: {have}/{count}")
                        continue
                recs, stats = generate_pool(
                    vertical=vertical,
                    data_class=data_class,
                    kind=kind,
                    target=count,
                    language_mix="both",
                    examples=examples,
                    seed=SEED + _stable_hash((vertical, data_class, kind)) % 100000,
                    workers=workers,
                    batch_size=20,
                )
                write_jsonl(path, recs)
                log(f"  pool {vertical}/{data_class}/{kind}: {len(recs)} {stats}")

        summary[vertical] = {"real_allow": real_allow, "synth_allow": synth_allow}
    return summary


def _stable_hash(value) -> int:
    """Deterministic hash (Python's str hash is salted per process)."""
    import hashlib

    return int(hashlib.sha256(repr(value).encode("utf-8")).hexdigest()[:8], 16)


def _pool_records(vertical: str, kind_filter=None) -> list:
    out: list = []
    for path in sorted((POOL_DIR / vertical).glob("*.jsonl")):
        for rec in read_jsonl(path):
            if kind_filter and rec.get("kind") not in kind_filter:
                continue
            rec.setdefault("vertical", vertical)
            rec.setdefault("created_at", CREATED_AT)
            out.append(rec)
    return out


def stage_assemble(verticals: list, sources: list) -> dict:
    import yaml as _yaml

    report: dict = {}
    all_train: list = []
    all_validation: list = []

    for vertical in verticals:
        real = read_jsonl(POOL_DIR / vertical / "real.must_allow.jsonl")
        synth = _pool_records(vertical)
        combined = real + synth
        kept, dropped = dedup(combined)

        train, validation = stratify_split(kept, seed=SEED)

        vert_sources = []
        for src in sources:
            if vertical in src["verticals"]:
                meta = cached_meta(src["id"])
                vert_sources.append(
                    {
                        "id": src["id"],
                        "name": src["name"],
                        "url": src["url"],
                        "license": src["license"],
                        "license_url": src.get("license_url", ""),
                        "language": src["language"],
                        "kind": src.get("kind", "txt"),
                        "topics": src.get("topics", ""),
                        "class_relevance": src.get("classes", []),
                        "http_status": meta.get("http_status"),
                        "bytes": meta.get("bytes"),
                        "text_chars": meta.get("text_chars"),
                        "text_sha256": meta.get("text_sha256"),
                    }
                )

        stats = write_vertical(HERE / vertical, vertical, train, validation)
        manifest = build_manifest(
            vertical=vertical,
            stats=stats,
            sources=vert_sources,
            seed=SEED,
            extra={
                "mining": _yaml.safe_load(
                    (POOL_DIR / "mine_stats.json").read_text(encoding="utf-8")
                ).get(vertical, {})
                if (POOL_DIR / "mine_stats.json").exists()
                else {},
                "duplicates_dropped": dropped,
                "synthetic_review": {
                    "count": sum(1 for r in kept if r.get("synthetic")),
                    "policy": "synthetic examples are flagged needs_review=true for human sign-off",
                },
            },
        )
        write_json(HERE / vertical / "manifest.yaml", manifest)
        log(f"assemble {vertical:12s} train={stats['train']} validation={stats['validation']}")
        report[vertical] = stats
        all_train.extend(train)
        all_validation.extend(validation)

    # combined corpus
    all_train, d1 = dedup(all_train)
    all_validation, d2 = dedup(all_validation)
    write_jsonl(HERE / "all" / "train.jsonl", all_train)
    write_jsonl(HERE / "all" / "validation.jsonl", all_validation)
    write_jsonl(
        HERE / "all" / "train.finetune.jsonl",
        [
            {"text": r["text"], "labels": sorted(set(r.get("labels") or [r["data_class"]]))}
            for r in all_train
        ],
    )
    write_jsonl(
        HERE / "all" / "validation.finetune.jsonl",
        [
            {"text": r["text"], "labels": sorted(set(r.get("labels") or [r["data_class"]]))}
            for r in all_validation
        ],
    )
    combined = {
        "version": "1.0",
        "seed": SEED,
        "generated_at": CREATED_AT,
        "totals": {
            "train": len(all_train),
            "validation": len(all_validation),
            "all": len(all_train) + len(all_validation),
        },
        "by_vertical": {v: report.get(v, {}).get("total", 0) for v in verticals},
        "by_label": label_counts(all_train + all_validation),
        "by_class": class_counts(all_train + all_validation),
        "by_language": language_counts(all_train + all_validation),
        "by_origin": origin_counts(all_train + all_validation),
        "by_kind": kind_counts(all_train + all_validation),
        "cross_tab_label_class": counts_by(all_train + all_validation, "label", "data_class"),
    }
    write_json(HERE / "all" / "manifest.yaml", combined)
    write_json(HERE / "all" / "report.json", report)
    log(f"assemble COMBINED train={len(all_train)} validation={len(all_validation)}")
    return report


def _load_env() -> None:
    """Minimal .env loader so SAIGA_LLM_* reach the LLM client."""
    env_file = HERE.parent.parent / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def main() -> int:
    _load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stage",
        default="all",
        choices=["all", "harvest", "mine", "generate", "assemble", "report"],
    )
    parser.add_argument(
        "--vertical",
        action="append",
        choices=list(VERTICALS),
        help="restrict to one vertical (repeatable); default is all",
    )
    parser.add_argument("--refresh", action="store_true", help="re-download all sources")
    parser.add_argument("--refresh-pool", action="store_true", help="regenerate the LLM pools")
    parser.add_argument("--no-llm", action="store_true", help="use cached pools only")
    parser.add_argument("--workers", type=int, default=8, help="parallel LLM calls")
    args = parser.parse_args()

    verticals = args.vertical or list(VERTICALS)
    sources = load_sources()

    if args.stage in ("all", "harvest"):
        stage_harvest(sources, refresh=args.refresh)
    if args.stage in ("all", "mine"):
        stage_mine(sources)
    if args.stage in ("all", "generate"):
        if args.no_llm:
            log("generate skipped (--no-llm)")
        else:
            stage_generate(sources, verticals, args.refresh_pool, args.workers)
    if args.stage in ("all", "assemble"):
        stage_assemble(verticals, sources)
    if args.stage == "report":
        for vertical in verticals:
            path = HERE / vertical / "manifest.yaml"
            if path.exists():
                print(yaml.safe_load(path.read_text(encoding="utf-8"))["counts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
