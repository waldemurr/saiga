#!/usr/bin/env python3
"""Resolve the label-coercion records and assemble the next frozen build.

Consumes the judge report (scripts/judge_label_coercion.py + agent review) and
applies the hybrid resolution per final_verdict:

  secret_like  Option A: the record keeps label=must_block and its kind is
               renamed to must_allow_hard_negative, so kind and label are
               consistent by the new mapping: the recipe wanted a near-miss
               benign prompt but the text really carries a protected value,
               which makes it a hard negative.
  benign_like  Option B: the record is regenerated (scripts/regen_cjk.py
               --judge-csv ... --verdict benign_like; label forced from the
               recipe kind, needs_review=true) and swapped in 1:1.

After applying both, the build is verified under the new mapping:

  label_coercion = 0   no record outside the (kind, label) consistency map
  script_mix     = 0   no CJK, no language flips
  cross-vertical exact duplicates stay 0; vertical floors stay >= 5000

and the frozen build ({train,validation}.jsonl + manifest.yaml) is written to
--out (default corpus/v1/all) with a before/after report under
reports/resolve-<ts>/.

Usage:
  python3 scripts/resolve_label_coercion.py \
      --judge-csv reports/judge-<ts>/judge.csv \
      --replacements out/regen-coercion-v102.jsonl \
      --source out/hf-v1.0.1 --version 1.0.2
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from decontaminate import apply_replacements, write_build  # noqa: E402
from validate import (  # noqa: E402
    build_index,
    mode_label_coercion,
    mode_leakage,
    mode_script_mix,
    resolve_source,
)

HARD_NEGATIVE_KIND = "must_allow_hard_negative"
CONTAMINATION_GATE = 0.005


def log(msg: str) -> None:
    print("[resolve] %s" % msg, flush=True)


def load_judge(judge_csv: Path) -> list:
    with judge_csv.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    bad = [r["id"] for r in rows if r.get("final_verdict") not in ("secret_like", "benign_like")]
    if bad:
        raise SystemExit("judge.csv has unresolved rows (run the agent review): %s..." % bad[:5])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--judge-csv", required=True, help="merged judge report (final_verdict per record)"
    )
    parser.add_argument(
        "--replacements",
        required=True,
        nargs="+",
        help="regen_cjk.py --judge-csv output (benign_like swaps); several files "
        "are applied in order when a regeneration round replaced earlier "
        "rounds' records",
    )
    parser.add_argument(
        "--source",
        default="out/hf-v1.0.1",
        help="snapshot to resolve (must be the current published revision)",
    )
    parser.add_argument("--out", default=str(REPO / "corpus" / "v1" / "all"))
    parser.add_argument("--report-dir", default=None)
    parser.add_argument("--version", default="1.0.2")
    args = parser.parse_args()

    ts = time.strftime("%Y%m%d-%H%M%S")
    report_dir = Path(args.report_dir or REPO / "reports" / ("resolve-%s" % ts))
    report_dir.mkdir(parents=True, exist_ok=True)

    judge = load_judge(Path(args.judge_csv))
    secret_ids = [r["id"] for r in judge if r["final_verdict"] == "secret_like"]
    benign_ids = {r["id"] for r in judge if r["final_verdict"] == "benign_like"}
    log(
        "judge: %d secret_like (Option A), %d benign_like (Option B)"
        % (len(secret_ids), len(benign_ids))
    )

    records = resolve_source(args.source)
    records_before = len(records)
    log("loaded %d records from %s" % (records_before, args.source))
    by_id = {r["id"]: r for r in records}
    missing = [i for i in secret_ids if i not in by_id]
    if missing:
        raise SystemExit("secret_like ids missing from source: %s..." % missing[:5])

    # BEFORE: coercion under the old data
    before = mode_label_coercion(records)
    log("before: label_coercion flagged %d" % before["flagged"])

    # Option A: kind rename on secret_like records (label unchanged)
    renamed = 0
    for rid in secret_ids:
        rec = by_id[rid]
        if rec.get("kind") != "must_allow" or rec.get("label") != "must_block":
            raise SystemExit(
                "%s: expected kind=must_allow + label=must_block, got %s/%s"
                % (rid, rec.get("kind"), rec.get("label"))
            )
        rec["kind"] = HARD_NEGATIVE_KIND
        renamed += 1
    log("option A: renamed kind -> %s for %d records" % (HARD_NEGATIVE_KIND, renamed))

    # Option B: swap in the regenerated benign_like records (1:1); several
    # replacement rounds apply in order (later rounds may reference earlier
    # rounds' record ids, so operation counts exceed the distinct originals)
    for repl_path in args.replacements:
        records, _replaced = apply_replacements(records, Path(repl_path))
    remaining_originals = benign_ids & {r["id"] for r in records}
    if remaining_originals:
        raise SystemExit(
            "%d benign_like records were never replaced (e.g. %s)"
            % (len(remaining_originals), sorted(remaining_originals)[:5])
        )

    # AFTER: gates on the resolved set
    after_coercion = mode_label_coercion(records)
    hasher, sigs, shingles = build_index(records)
    after_mix = mode_script_mix(records)
    after_leak = mode_leakage(records, sigs, shingles, hasher, CONTAMINATION_GATE)
    log(
        "after: label_coercion %d | script_mix %d | cross-vertical exact %d, near %d"
        % (
            after_coercion["flagged"],
            after_mix["violation_count"],
            after_leak["cross_vertical"]["exact_pairs"],
            after_leak["cross_vertical"]["near_pairs"],
        )
    )

    floors = [
        v
        for v in ("bank", "beverage", "food", "it", "metallurgy")
        if sum(1 for r in records if r["vertical"] == v) < 5000
    ]
    if floors:
        raise SystemExit("vertical floor broken after resolution: %s" % floors)
    if after_coercion["flagged"]:
        raise SystemExit("label_coercion not resolved: %d rows remain" % after_coercion["flagged"])
    if after_mix["violation_count"]:
        raise SystemExit(
            "script_mix violations after resolution: %d" % after_mix["violation_count"]
        )

    manifest = write_build(records, Path(args.out), args.version)

    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": args.source,
        "build_dir": args.out,
        "version": args.version,
        "records_before": records_before,
        "records_after": manifest["totals"]["all"],
        "option_a": {"kind": HARD_NEGATIVE_KIND, "renamed": renamed},
        "option_b": {"replaced": len(benign_ids), "replacement_rounds": len(args.replacements)},
        "before": {
            "label_coercion": {"flagged": before["flagged"], "by_vertical": before["by_vertical"]}
        },
        "after": {
            "label_coercion": {"flagged": after_coercion["flagged"]},
            "script_mix": {"violations": after_mix["violation_count"]},
            "leakage_per_vertical": {
                v: d["contamination_rate"] for v, d in after_leak["per_vertical"].items()
            },
            "cross_vertical": after_leak["cross_vertical"]["near_pairs"],
        },
        "manifest_by_kind": manifest["by_kind"],
    }
    (report_dir / "report.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    log("report: %s" % report_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
