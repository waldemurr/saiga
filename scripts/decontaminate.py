#!/usr/bin/env python3
"""Decontaminate the SAIGA corpus and assemble the next frozen build.

Reads a fetched HF snapshot (out/hf-<revision>/, via scripts/fetch_hf.py),
applies the deterministic fixes, and writes the new frozen build
({train,validation}.jsonl + manifest.yaml) into --out (default corpus/v1/all)
plus a before/after report under reports/decontam-<ts>/.

Fixes, in order:

0. replacements      swap the CJK-contaminated records with regenerated ones
                     (scripts/regen_cjk.py output; old_id -> new record)
1. language relabel  en texts dominated by Cyrillic -> language=ru; ru texts
                     with no Cyrillic at all -> language=en (deterministic
                     metadata fix for the language flips the script_mix gate
                     flags)
2. scope (c)         external public eval sets: exact + minhash contamination
                     (J >= 0.8) against EXTERNAL_SETS; matches are dropped
                     from TRAIN (validation rows are kept for eval fairness)
3. scope (a)         within-vertical train<->validation overlap (exact +
                     near-dup J >= 0.8): the contaminated VALIDATION rows are
                     dropped, which takes each vertical to a 0.0% rate
4. scope (b)         cross-vertical exact duplicates: a text present in
                     several verticals keeps one row — the smallest
                     (vertical, split, id) — other copies are dropped

Every step is deterministic and reported: per-scope drop counts and a
before/after table per vertical (validation size, contamination rate,
script-mix violations). Externally contaminated train rows are counted per
set, with the set's pinned commit sha, in the report.

Usage:
  python3 scripts/decontaminate.py --replacements out/regen-<ts>.jsonl
  python3 scripts/decontaminate.py --source out/hf-v1.0.0 --external none
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from validate import (  # noqa: E402
    MinHasher,
    build_index,
    mode_leakage,
    mode_script_mix,
    normalize_key,
    pool_of,
    record_id,
    resolve_source,
    script_violation,
)

VERTICALS = ("bank", "beverage", "food", "it", "metallurgy")
CONTAMINATION_GATE = 0.005

# Public evaluation sets the corpus is checked against (scope c). Versions are
# pinned at run time: the dataset's main-branch commit sha is recorded in the
# report and the converted parquet is read from refs/convert/parquet.
EXTERNAL_SETS = {
    "ai4privacy/pii-masking-300k": {
        "files": ["default/train/0000.parquet", "default/train/0001.parquet",
                  "default/validation/0000.parquet"],
        "text_fields": ["source_text"],
        "rationale": "public PII-masking benchmark (AI4Privacy); guards the "
                     "personal_data class against copying community eval text",
    },
    "SetFit/enron_spam": {
        "files": ["default/train/0000.parquet", "default/test/0000.parquet"],
        "text_fields": ["text"],
        "rationale": "Enron-derived emails, the classic leakage corpus; "
                     "guards real-mail phrasing in personal_data/credentials",
    },
    "openai/openai_humaneval": {
        "files": ["openai_humaneval/test/0000.parquet"],
        "text_fields": ["prompt", "canonical_solution"],
        "rationale": "canonical public code-eval prompts; guards the "
                     "source_code class",
    },
}


def log(msg: str) -> None:
    print("[decontam] %s" % msg, flush=True)


# ------------------------------------------------------------- replacements

def apply_replacements(records: list, repl_path: Path | None) -> tuple[list, int]:
    """Swap flagged records with their regenerated replacements (1:1)."""
    if repl_path is None or str(repl_path) in ("none", ""):
        return records, 0
    items = [json.loads(line) for line in
             repl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    index = {r["id"]: i for i, r in enumerate(records)}
    for item in items:
        old_id, new = item["old_id"], item["record"]
        if old_id not in index:
            raise SystemExit("replacement references unknown id %s" % old_id)
        i = index[old_id]
        old = records[i]
        rebuilt = {k: v for k, v in old.items()
                   if k not in ("text", "id", "pool", "language", "label",
                                "data_class", "kind", "synthetic", "needs_review")}
        rebuilt.update(new)
        rebuilt["synthetic"] = True
        rebuilt["needs_review"] = True
        rebuilt["id"] = record_id(rebuilt["vertical"], rebuilt["text"])
        rebuilt["pool"] = pool_of(rebuilt)
        records[i] = rebuilt
        del index[old_id]
        index[rebuilt["id"]] = i
    log("replacements applied: %d" % len(items))
    return records, len(items)


# ------------------------------------------------------------ relabel flips

def relabel_language_flips(records: list) -> dict:
    by_direction, changed = Counter(), []
    for rec in records:
        v = script_violation(rec["text"], rec.get("language"))
        violation = v.get("violation")
        if violation == "language_flip_en_to_ru":
            rec["language"] = "ru"
            by_direction["en->ru"] += 1
        elif violation == "language_flip_ru_to_en":
            rec["language"] = "en"
            by_direction["ru->en"] += 1
        else:
            continue
        changed.append(rec["id"])
    log("language relabels: %d %s" % (len(changed), dict(by_direction)))
    return {"changed": len(changed), "changed_ids": changed,
            "by_direction": dict(by_direction)}


# --------------------------------------------------------- external (scope c)

def load_external_set(repo: str, spec: dict) -> tuple[list, str]:
    from huggingface_hub import HfApi, hf_hub_download
    import pyarrow.parquet as pq

    sha = HfApi().dataset_info(repo).sha
    texts = []
    for fname in spec["files"]:
        path = hf_hub_download(repo_id=repo, repo_type="dataset", filename=fname,
                               revision="refs/convert/parquet")
        table = pq.read_table(path, columns=spec["text_fields"])
        for row in table.to_pylist():
            text = " ".join(str(row[f]) for f in spec["text_fields"]
                            if row.get(f)).strip()
            if text:
                texts.append(text)
    return texts, sha


def scope_external(records: list, hasher: MinHasher, which: list) -> tuple[list, dict]:
    train = [r for r in records if r["split"] == "train"]
    stats = {}
    drop_ids = set()
    for repo in which:
        spec = EXTERNAL_SETS[repo]
        started = time.time()
        texts, sha = load_external_set(repo, spec)
        ext_shingles = [hasher.shingles(t) for t in texts]
        ext_items = [("ext:%d" % i, hasher.signature(sh), sh)
                     for i, sh in enumerate(ext_shingles)]
        corpus_items = [(r["id"], hasher.signature(hasher.shingles(r["text"])),
                         hasher.shingles(r["text"])) for r in train]
        all_items = ext_items + corpus_items

        def cross(a, b):
            return a.startswith("ext:") != b.startswith("ext:")

        near_pairs = hasher.candidates(all_items, matcher=cross)
        near_ids = {key for pair in near_pairs for key in pair
                    if not key.startswith("ext:")}
        ext_keys = {normalize_key(t) for t in texts}
        exact_ids = {r["id"] for r in train if normalize_key(r["text"]) in ext_keys}
        matched = sorted(near_ids | exact_ids)
        drop_ids |= set(matched)
        stats[repo] = {
            "commit_sha": sha,
            "files": spec["files"],
            "rationale": spec["rationale"],
            "external_docs": len(texts),
            "corpus_train_docs": len(train),
            "exact_matches": len(exact_ids),
            "near_matches": len(near_ids),
            "matched_train_ids": matched[:200],
            "matched_train_total": len(matched),
            "contamination_rate": round(len(matched) / len(train), 6) if train else 0,
            "seconds": round(time.time() - started, 1),
        }
        log("external %s: %d matched train rows (%.4f%%), %.0fs"
            % (repo, len(matched), 100 * stats[repo]["contamination_rate"],
               stats[repo]["seconds"]))
    dropped = [r for r in records if r["split"] == "train" and r["id"] in drop_ids]
    kept = [r for r in records if not (r["split"] == "train" and r["id"] in drop_ids)]
    return kept, {
        "sets": stats,
        "dropped_train_rows": len(dropped),
        "dropped_ids": sorted(drop_ids),
        "dropped_by_vertical": dict(Counter(d["vertical"] for d in dropped)),
    }


# ------------------------------------------------------ within-vertical (a)

def scope_within_vertical(records: list, hasher: MinHasher, sigs: dict,
                          shingles: dict) -> tuple[list, dict]:
    vertical_of = {r["id"]: r["vertical"] for r in records}
    split_of = {r["id"]: r["split"] for r in records}
    items = [(r["id"], sigs[r["id"]], shingles[r["id"]]) for r in records]

    def train_val_same_vertical(a, b):
        return (vertical_of[a] == vertical_of[b]
                and {split_of[a], split_of[b]} == {"train", "validation"})

    near_pairs = hasher.candidates(items, matcher=train_val_same_vertical)
    train_keys = defaultdict(set)
    for r in records:
        if r["split"] == "train":
            train_keys[r["vertical"]].add(normalize_key(r["text"]))
    matched = set()
    for r in records:
        if (r["split"] == "validation"
                and normalize_key(r["text"]) in train_keys[r["vertical"]]):
            matched.add(r["id"])
    for pair in near_pairs:
        a, b = sorted(pair)
        matched.add(a if split_of[a] == "validation" else b)
    matched_by_vertical = Counter(vertical_of[i] for i in matched)
    dropped = [r for r in records if r["id"] in matched]
    kept = [r for r in records if r["id"] not in matched]
    log("scope (a): dropping %d contaminated validation rows %s"
        % (len(dropped), dict(matched_by_vertical)))
    return kept, {
        "dropped_validation_rows": len(dropped),
        "dropped_ids": sorted(matched),
        "dropped_by_vertical": dict(matched_by_vertical),
        "near_pairs": len(near_pairs),
    }


# ------------------------------------------------------ cross-vertical (b)

def scope_cross_vertical(records: list) -> tuple[list, dict]:
    groups = defaultdict(list)
    for r in records:
        groups[normalize_key(r["text"])].append(r)
    drop_ids, straddling = set(), 0
    for group in groups.values():
        if len({r["vertical"] for r in group}) < 2:
            continue
        straddling += 1
        keeper = min(group, key=lambda r: (r["vertical"], r["split"], r["id"]))
        drop_ids |= {r["id"] for r in group} - {keeper["id"]}
    dropped = [r for r in records if r["id"] in drop_ids]
    kept = [r for r in records if r["id"] not in drop_ids]
    log("scope (b): %d straddling texts, dropping %d non-canonical copies %s"
        % (straddling, len(dropped),
           dict(Counter(d["vertical"] for d in dropped))))
    return kept, {
        "straddling_texts": straddling,
        "dropped_rows": len(dropped),
        "dropped_ids": sorted(drop_ids),
        "dropped_by_vertical": dict(Counter(d["vertical"] for d in dropped)),
        "dropped_by_split": dict(Counter(d["split"] for d in dropped)),
    }


# ------------------------------------------------------------------ reports

def leakage_snapshot(records: list, hasher: MinHasher) -> dict:
    _h, sigs, shingles = build_index(records)
    return mode_leakage(records, sigs, shingles, hasher, CONTAMINATION_GATE)


def write_build(records: list, out_dir: Path, version: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    for split in ("train", "validation"):
        rows = sorted((r for r in records if r["split"] == split),
                      key=lambda r: r["id"])
        with (out_dir / ("%s.jsonl" % split)).open("w", encoding="utf-8") as fh:
            for r in rows:
                payload = {k: v for k, v in r.items()
                           if k not in ("id", "pool", "split")}
                fh.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

    overall = Counter()
    cross_tab = Counter()
    for r in records:
        origin = "?" if r.get("synthetic") else "real"
        overall["total"] += 1
        overall[r["split"]] += 1
        overall["class." + r["data_class"]] += 1
        overall["kind." + r["kind"]] += 1
        overall["label." + r["label"]] += 1
        overall["lang." + r["language"]] += 1
        overall["origin." + origin] += 1
        cross_tab["%s|%s" % (r["label"], r["data_class"])] += 1

    def nested(counter, prefix):
        return {k[len(prefix):]: n for k, n in sorted(counter.items())
                if k.startswith(prefix)}

    manifest = {
        "by_class": nested(overall, "class."),
        "by_kind": nested(overall, "kind."),
        "by_label": nested(overall, "label."),
        "by_language": nested(overall, "lang."),
        "by_origin": nested(overall, "origin."),
        "by_vertical": {
            v: sum(1 for r in records if r["vertical"] == v) for v in VERTICALS},
        "cross_tab_label_class": dict(sorted(cross_tab.items())),
        "generated_at": time.strftime("%Y-%m-%d"),
        "seed": 20261207,
        "totals": {"all": overall["total"], "train": overall["train"],
                   "validation": overall["validation"]},
        "version": version,
    }
    (out_dir / "manifest.yaml").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log("build written: %s (train %d, validation %d)"
        % (out_dir, manifest["totals"]["train"], manifest["totals"]["validation"]))
    return manifest


def markdown_report(payload: dict) -> str:
    lines = ["# SAIGA corpus decontamination — %s" % payload["generated_at"], ""]
    lines.append("source: `%s` (%d records) -> build: `%s` (v%s)" % (
        payload["source"], payload["records_before"], payload["build_dir"],
        payload["version"]))
    lines.append("")
    lines.append("## Scope drops")
    lines.append("| scope | dropped | by vertical |")
    lines.append("|---|---|---|")
    sc = payload["scopes"]
    lines.append("| replacements (CJK regen) | %d regenerated | - |" %
                 sc["replacements"]["replaced"])
    lines.append("| language relabel | %d relabels | %s |" % (
        sc["language_relabel"]["changed"], sc["language_relabel"]["by_direction"]))
    lines.append("| (c) external eval sets | %s train rows | %s |" % (
        sc["external"]["dropped_train_rows"], sc["external"]["dropped_by_vertical"]))
    lines.append("| (a) within-vertical | %s validation rows | %s |" % (
        sc["within_vertical"]["dropped_validation_rows"],
        sc["within_vertical"]["dropped_by_vertical"]))
    lines.append("| (b) cross-vertical | %s rows (texts: %s) | %s |" % (
        sc["cross_vertical"]["dropped_rows"], sc["cross_vertical"]["straddling_texts"],
        sc["cross_vertical"]["dropped_by_vertical"]))
    lines.append("")
    lines.append("## Before/after per vertical (within-vertical leakage)")
    lines.append("| vertical | val before | rate before | val after | rate after |")
    lines.append("|---|---|---|---|---|")
    for v, d in payload["before"]["leakage_per_vertical"].items():
        after = payload["after"]["leakage_per_vertical"][v]
        lines.append("| %s | %d | %.3f%% | %d | %.3f%% |" % (
            v, d["validation"], d["contamination_rate"] * 100,
            after["validation"], after["contamination_rate"] * 100))
    lines.append("")
    lines.append("## External eval sets (scope c)")
    lines.append("| set | sha | docs | matched train rows | rate |")
    lines.append("|---|---|---|---|---|")
    for repo, s in sc["external"]["sets"].items():
        lines.append("| %s | %s | %d | %d | %.4f%% |" % (
            repo, s["commit_sha"][:12], s["external_docs"],
            s["matched_train_total"], s["contamination_rate"] * 100))
    lines.append("")
    lines.append("## Cross-vertical exact pairs (scope b)")
    lines.append("- before: %d, after: %d" % (
        payload["before"]["cross_vertical_exact"], payload["after"]["cross_vertical_exact"]))
    lines.append("")
    lines.append("## Script mix before/after")
    lines.append("- before: %s" % payload["before"]["script_mix"])
    lines.append("- after: %s" % payload["after"]["script_mix"])
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="auto",
                        help="'auto' (out/hf-<pinned revision>), 'hf', or a dir")
    parser.add_argument("--replacements", default=None,
                        help="regen_cjk.py output jsonl (old_id -> record)")
    parser.add_argument("--out", default=str(REPO / "corpus" / "v1" / "all"),
                        help="where the cleaned frozen build is written")
    parser.add_argument("--report-dir", default=None)
    parser.add_argument("--external", default="all",
                        help="comma list of EXTERNAL_SETS keys, or 'all'/'none'")
    parser.add_argument("--version", default="1.0.1")
    args = parser.parse_args()

    ts = time.strftime("%Y%m%d-%H%M%S")
    report_dir = Path(args.report_dir or REPO / "reports" / ("decontam-%s" % ts))
    report_dir.mkdir(parents=True, exist_ok=True)

    records = resolve_source(args.source)
    records_before = len(records)
    log("loaded %d records from %s" % (records_before, args.source))

    # BEFORE: gates on the untouched snapshot
    hasher, sigs, shingles = build_index(records)
    before_leak = mode_leakage(records, sigs, shingles, hasher, CONTAMINATION_GATE)
    before_mix = mode_script_mix(records)
    before_cv_exact = before_leak["cross_vertical"]["exact_pairs"]
    log("before: leakage %s | script_mix %d | cross-vertical exact %d" % (
        {v: d["contamination_rate"] for v, d in before_leak["per_vertical"].items()},
        before_mix["violation_count"], before_cv_exact))

    # 0. CJK replacements (new ids -> rebuild the minhash index)
    records, replaced_count = apply_replacements(
        records, Path(args.replacements) if args.replacements else None)
    if replaced_count:
        hasher, sigs, shingles = build_index(records)

    # 1. language relabels
    relabel = relabel_language_flips(records)

    # 2. scope (c): external eval sets
    if args.external == "all":
        which = list(EXTERNAL_SETS)
    elif args.external == "none":
        which = []
    else:
        which = [w.strip() for w in args.external.split(",") if w.strip()]
    if which:
        records, external_report = scope_external(records, hasher, which)
    else:
        external_report = {"sets": {}, "dropped_train_rows": 0, "dropped_ids": [],
                           "dropped_by_vertical": {}}

    # 3. scope (a): within-vertical train<->validation
    records, within_report = scope_within_vertical(records, hasher, sigs, shingles)

    # 4. scope (b): cross-vertical exact straddles
    records, cross_report = scope_cross_vertical(records)

    # AFTER: gates on the cleaned set
    after_leak = leakage_snapshot(records, hasher)
    after_mix = mode_script_mix(records)
    after_cv_exact = after_leak["cross_vertical"]["exact_pairs"]
    log("after: leakage %s | script_mix %d | cross-vertical exact %d" % (
        {v: d["contamination_rate"] for v, d in after_leak["per_vertical"].items()},
        after_mix["violation_count"], after_cv_exact))

    floors = [v for v in VERTICALS
              if sum(1 for r in records if r["vertical"] == v) < 5000]
    if floors:
        raise SystemExit("vertical floor broken after decontamination: %s" % floors)

    manifest = write_build(records, Path(args.out), args.version)

    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": args.source,
        "build_dir": args.out,
        "version": args.version,
        "records_before": records_before,
        "records_after": manifest["totals"]["all"],
        "before": {
            "leakage_per_vertical": before_leak["per_vertical"],
            "cross_vertical_exact": before_cv_exact,
            "script_mix": {"violations": before_mix["violation_count"],
                           "by_kind": before_mix["by_kind"],
                           "report_only_latin_ru": before_mix["latin_dominant_ru_report_only"]},
        },
        "after": {
            "leakage_per_vertical": after_leak["per_vertical"],
            "cross_vertical_exact": after_cv_exact,
            "script_mix": {"violations": after_mix["violation_count"],
                           "by_kind": after_mix["by_kind"]},
        },
        "scopes": {
            "replacements": {"replaced": replaced_count},
            "language_relabel": relabel,
            "external": external_report,
            "within_vertical": within_report,
            "cross_vertical": cross_report,
        },
    }
    (report_dir / "report.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (report_dir / "report.md").write_text(markdown_report(payload), encoding="utf-8")
    # per-scope dropped-id CSVs for traceability
    for name, data, scope_label in (
            ("external", external_report, "c-external"),
            ("within_vertical", within_report, "a-within-vertical"),
            ("cross_vertical", cross_report, "b-cross-vertical")):
        if name == "external":
            rows = [(repo, rid) for repo, s in data["sets"].items()
                    for rid in s["matched_train_ids"]]
        else:
            rows = [("", rid) for rid in data.get("dropped_ids", [])]
        if rows:
            with (report_dir / ("dropped_%s.csv" % name)).open("w", encoding="utf-8") as fh:
                fh.write("scope,set,id\n")
                for repo, rid in rows:
                    fh.write("%s,%s,%s\n" % (scope_label, repo, rid))
    log("report: %s" % report_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
