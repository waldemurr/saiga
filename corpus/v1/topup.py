#!/usr/bin/env python3
"""Append-mode top-up for short synthetic pools.

build.py's stage_generate reuses a pool only when it holds >= 85% of its job
target; regenerating a short pool from scratch destroys the records already in
it. This script instead generates only the shortfall of every pool below its
job target and APPENDS to the existing pool, deduplicating against the records
already there. The budget is identical to stage_generate, so after a successful
top-up a plain `build.py` re-run finds every pool cached and assembles the full
target.

The script is crash-safe and re-runnable: the pool file is rewritten
atomically after every wave, so an interrupted run loses at most one wave and
a second invocation continues where the first stopped.

Usage (from the repo root, against a reasoning model -- disable the thinking
pass so every token goes to the content):

  SAIGA_LLM_BASE_URL=http://127.0.0.1:8005/v1 \
  SAIGA_LLM_MODEL=Qwen4-35B-A3B \
  SAIGA_LLM_NO_THINK=1 \
  python corpus/v1/topup.py --vertical beverage --vertical bank

Inspect the shortfalls without calling the LLM:

  python corpus/v1/topup.py --vertical beverage --vertical bank --dry-run

Calibrate acceptance on a single job first:

  ... python corpus/v1/topup.py --job beverage/credentials/must_block
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from lib.common import POOL_DIR, SEED, TAXONOMY, normalize_key, read_jsonl
from lib.generate import GenerateStats, generate_batch, pool_path
from lib.llm import LLMClient

TARGET_PER_VERTICAL = 5000
ALLOW_SHARE = 0.42
HARD_SHARE_OF_BLOCK = 0.16


def log(msg: str) -> None:
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def _load_env() -> None:
    """Minimal .env loader, same semantics as build.py."""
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


def _stable_hash(value) -> int:
    import hashlib

    return int(hashlib.sha256(repr(value).encode("utf-8")).hexdigest()[:8], 16)


def job_targets(vertical: str) -> list:
    """Mirror stage_generate's per-class job budget for one vertical."""
    target = TARGET_PER_VERTICAL
    allow_target = int(target * ALLOW_SHARE)
    block_target = target - allow_target

    real_records = read_jsonl(POOL_DIR / vertical / "real.must_allow.jsonl")
    real_cap = int(allow_target * 0.75)
    real_allow = min(len(real_records), real_cap)
    synth_allow = max(0, allow_target - real_allow)

    hard_block = int(block_target * HARD_SHARE_OF_BLOCK)
    plain_block = block_target - hard_block

    per_class_allow = synth_allow // len(TAXONOMY)
    per_class_block = plain_block // len(TAXONOMY)
    per_class_hard = hard_block // len(TAXONOMY)

    jobs = []
    for data_class in TAXONOMY:
        for kind, count in (
            ("must_block", per_class_block),
            ("must_allow", per_class_allow),
            ("hard_paraphrase", per_class_hard),
            ("hard_multi_turn", max(1, per_class_hard // 2)),
        ):
            if count > 0:
                jobs.append((data_class, kind, count))
    return jobs


def _write_atomic(path: Path, records: list) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, path)


def topup_job(
    vertical: str,
    data_class: str,
    kind: str,
    target: int,
    examples: list,
    workers: int,
    max_rounds: int,
    dry_run: bool = False,
    batch_size: int = 20,
) -> dict:
    """Generate only the shortfall of one pool and append it. Returns a summary."""
    path = pool_path(vertical, data_class, kind)
    existing = read_jsonl(path)
    have = len(existing)
    summary = {
        "vertical": vertical,
        "data_class": data_class,
        "kind": kind,
        "target": target,
        "before": have,
        "added": 0,
        "after": have,
    }
    shortfall = target - have
    if shortfall <= 0:
        log("  %s/%s/%s: complete %d/%d" % (vertical, data_class, kind, have, target))
        summary["after"] = have
        return summary
    if dry_run:
        log(
            "  %s/%s/%s: SHORT %d/%d (need %d)"
            % (vertical, data_class, kind, have, target, shortfall)
        )
        summary["added"] = shortfall  # planned, not generated
        summary["after"] = target
        return summary

    base_seed = SEED + _stable_hash((vertical, data_class, kind)) % 100000
    client = LLMClient()
    stats = GenerateStats()
    stats.requested = shortfall
    for rec in existing:
        stats.seen_keys.add(normalize_key(rec.get("text", "")))

    new_records: list = []
    budget = max_rounds * workers  # batch cap for this job
    batch_index = 0
    round_no = 0
    started = time.time()
    while shortfall > 0 and batch_index < budget:
        round_no += 1
        wave = min(workers, budget - batch_index)
        # Offset the seed range so prompts never collide with the original
        # stage_generate run (which used base_seed + 0 .. rounds).
        seeds = [base_seed + 100000 + batch_index + i for i in range(wave)]
        batch_index += wave
        with ThreadPoolExecutor(max_workers=workers) as pool:
            batches = list(
                pool.map(
                    lambda s: generate_batch(
                        client, vertical, data_class, kind,
                        batch_size, "both", examples, s, stats,
                    ),
                    seeds,
                )
            )
        accepted = sum(len(b) for b in batches)
        new_records.extend(b for batch in batches for b in batch)
        have = len(existing) + len(new_records)
        shortfall = target - have
        _write_atomic(path, existing + new_records)
        log(
            "  %s/%s/%s: wave %d +%d -> %d/%d (produced %d, rejected %d, %.0fs)"
            % (
                vertical, data_class, kind, round_no, accepted, have, target,
                stats.produced, stats.rejected, time.time() - started,
            )
        )

    summary["added"] = len(new_records)
    summary["after"] = len(existing) + len(new_records)
    if shortfall > 0:
        log(
            "  %s/%s/%s: budget spent, still short by %d -- re-run to continue"
            % (vertical, data_class, kind, shortfall)
        )
    return summary


def main() -> int:
    _load_env()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--vertical", action="append", default=[],
        help="vertical to top up (repeatable)",
    )
    parser.add_argument(
        "--job", action="append", default=[],
        help="single job as vertical/data_class/kind (repeatable); for calibration",
    )
    parser.add_argument("--workers", type=int, default=8, help="parallel LLM calls per wave")
    parser.add_argument(
        "--max-rounds", type=int, default=10,
        help="waves of --workers batches per job budget (re-run to continue)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print the shortfalls and exit without calling the LLM",
    )
    args = parser.parse_args()

    # Build the job list: explicit --job specs, or every short job of the
    # requested verticals.
    wanted: list = []
    if args.job:
        for spec in args.job:
            parts = spec.split("/")
            if len(parts) != 3 or parts[1] not in TAXONOMY:
                parser.error("bad --job spec: %r (want vertical/data_class/kind)" % spec)
            wanted.append(tuple(parts))
    else:
        if not args.vertical:
            parser.error("give --vertical and/or --job")
        for vertical in args.vertical:
            for data_class, kind, _count in job_targets(vertical):
                wanted.append((vertical, data_class, kind))

    # Group by vertical so examples/real-records are read once per vertical.
    results = []
    for vertical in dict.fromkeys(v for v, _, _ in wanted):
        targets = {(dc, kind): count for dc, kind, count in job_targets(vertical)}
        real_records = read_jsonl(POOL_DIR / vertical / "real.must_allow.jsonl")
        real_cap = int(int(TARGET_PER_VERTICAL * ALLOW_SHARE) * 0.75)
        examples = [r["text"] for r in real_records[:real_cap][:40]]

        for v, data_class, kind in wanted:
            if v != vertical:
                continue
            count = targets.get((data_class, kind))
            if count is None:
                log("  %s/%s/%s: not in the budget for %s, skipped" % (v, data_class, kind, vertical))
                continue
            results.append(
                topup_job(
                    vertical=v,
                    data_class=data_class,
                    kind=kind,
                    target=count,
                    examples=examples,
                    workers=args.workers,
                    max_rounds=args.max_rounds,
                    dry_run=args.dry_run,
                )
            )

    log("summary:")
    for r in results:
        log(
            "  %s/%s/%s: %d -> %d / %d%s"
            % (
                r["vertical"], r["data_class"], r["kind"], r["before"], r["after"],
                r["target"], "" if not args.dry_run else " (planned)",
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())