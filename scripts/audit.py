#!/usr/bin/env python3
"""Audit the SAIGA corpus: script mix, label coercion, cross-vertical
boilerplate, and a deterministic manual-review sample.

The audit is the discovery pass that feeds the quality ledger and the
regeneration/relabelling fixes; scripts/validate.py carries the hard gates
(script_mix) that run in CI.

Usage:
    python3 scripts/audit.py                        # out/hf-<pinned revision>
    python3 scripts/audit.py --source out/hf-v1.0.0 # a fetched snapshot
    python3 scripts/audit.py --source hf            # straight from the Hub
    python3 scripts/audit.py --source out/hf-v1.0.0 --sample 20 --seed 20261207

Reports land in reports/audit-<ts>/: script_mix.csv, label_coercion.csv,
cross_vertical_straddle.csv, manual_sample.csv, summary.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from validate import (  # noqa: E402
    CJK_RE,
    CYRILLIC_RE,
    LATIN_RE,
    resolve_source,
)

# ---------- script detection (shared with validate.py) ----------
def script_violation(text: str, lang: str | None) -> dict:
    """None when the script agrees with the declared language, else details.

    cjk_chars          CJK anywhere -> contamination, always a violation
    language_flip_*    dominant script contradicts meta.language
    latin_dominant_ru  report-only: Russian prose full of code/identifiers
    """
    if CJK_RE.search(text):
        return {"violation": "cjk_chars",
                "chars": "".join(sorted(set(CJK_RE.findall(text))))[:20]}
    n_cyr = len(CYRILLIC_RE.findall(text))
    n_lat = len(LATIN_RE.findall(text))
    if lang == "en" and n_cyr > n_lat:
        return {"violation": "language_flip_en_to_ru", "cyr": n_cyr, "lat": n_lat}
    if lang == "ru" and n_cyr == 0 and n_lat > 0:
        return {"violation": "language_flip_ru_to_en", "cyr": n_cyr, "lat": n_lat}
    if lang == "ru" and n_lat > n_cyr:
        return {"violation": "latin_dominant_ru", "cyr": n_cyr, "lat": n_lat}
    return {}


# ---------- load ----------
def load(source: str) -> pd.DataFrame:
    records = resolve_source(source)
    return pd.DataFrame(records)


def flatten_meta(df: pd.DataFrame) -> pd.DataFrame:
    if "meta" in df.columns:  # raw parquet rows: meta is a JSON string
        df = df.copy()
        meta = df["meta"].map(
            lambda s: json.loads(s) if isinstance(s, str) and s else (s or {}))
        for key in ("data_class", "label", "kind", "language", "needs_review"):
            df[key] = meta.map(lambda m, k=key: m.get(k))
        df.drop(columns=["meta"], inplace=True)
    return df


# ---------- reports ----------
def report_script_mix(df: pd.DataFrame, out: Path) -> dict:
    rows = []
    for _, r in df.iterrows():
        v = script_violation(r["text"], r.get("language"))
        if v:
            rows.append({
                "id": r["id"],
                "vertical": r["vertical"],
                "split": r.get("split"),
                "language_meta": r.get("language"),
                "violation": v["violation"],
                "cyr": v.get("cyr"),
                "lat": v.get("lat"),
                "cjk_chars": v.get("chars", ""),
                "text": r["text"][:300],
            })
    bad = pd.DataFrame(rows)
    bad.to_csv(out / "script_mix.csv", index=False)
    gate_rows = bad[~bad["violation"].eq("latin_dominant_ru")] if len(bad) else bad
    return {
        "total_flagged": len(bad),
        "gate_flagged": len(gate_rows),  # CJK + language flips
        "report_only": int((bad["violation"] == "latin_dominant_ru").sum()) if len(bad) else 0,
        "by_violation": Counter(bad["violation"]).most_common() if len(bad) else [],
        "by_vertical": Counter(gate_rows["vertical"]).most_common() if len(gate_rows) else [],
    }


def report_label_coercion(df: pd.DataFrame, out: Path) -> dict:
    # kind says allow but label says block (or vice versa)
    rows = []
    for _, r in df.iterrows():
        k = r.get("kind")
        lab = r.get("label")
        if k in ("must_allow", "must_block") and lab and k != lab:
            rows.append({
                "id": r["id"],
                "vertical": r["vertical"],
                "split": r.get("split"),
                "kind": k,
                "label_meta": lab,
                "text": r["text"][:300],
            })
    bad = pd.DataFrame(rows)
    bad.to_csv(out / "label_coercion.csv", index=False)
    return {
        "total_flagged": len(bad),
        "by_vertical": Counter(bad["vertical"]).most_common() if len(bad) else [],
        "by_kind": Counter(bad["kind"]).most_common() if len(bad) else [],
    }


def report_cross_vertical_straddle(df: pd.DataFrame, out: Path) -> dict:
    # exact text appearing in more than one vertical
    by_text = defaultdict(list)
    for _, r in df.iterrows():
        by_text[r["text"]].append((r["vertical"], r["split"], r["id"]))
    rows = []
    for text, seen in by_text.items():
        verts = sorted({v for v, _, _ in seen})
        if len(verts) > 1:
            rows.append({
                "text": text[:300],
                "verticals": ",".join(verts),
                "splits": ",".join(sorted({s for _, s, _ in seen})),
                "n": len(seen),
                "ids": ";".join(sorted(i for _, _, i in seen))[:500],
            })
    bad = pd.DataFrame(rows)
    bad.to_csv(out / "cross_vertical_straddle.csv", index=False)
    return {"total_flagged": len(bad)}


def report_sample(df: pd.DataFrame, out: Path, n: int, seed: int) -> dict:
    picked = []
    for _v, g in df.groupby("vertical", sort=True):
        idx = pd.Series(range(len(g))).sample(
            n=min(n, len(g)), random_state=seed).index
        picked.append(g.iloc[idx])
    sample = pd.concat(picked, ignore_index=True)
    cols = [c for c in ("id", "vertical", "split", "text", "label", "kind",
                        "language", "data_class") if c in sample.columns]
    sample[cols].to_csv(out / "manual_sample.csv", index=False)
    return {"total": len(sample), "per_vertical": n, "seed": seed}


# ---------- main ----------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="auto",
                    help="'auto' (out/hf-<pinned revision>), 'hf', or a dir")
    ap.add_argument("--sample", type=int, default=20, help="per-vertical sample size")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out or REPO / "reports" / ("audit-%s" % ts))
    out.mkdir(parents=True, exist_ok=True)

    df = flatten_meta(load(args.source))
    print(f"loaded {len(df)} rows from {args.source}")

    summary = {
        "source": args.source,
        "rows": len(df),
        "script_mix": report_script_mix(df, out),
        "label_coercion": report_label_coercion(df, out),
        "cross_vertical_straddle": report_cross_vertical_straddle(df, out),
        "manual_sample": report_sample(df, out, args.sample, args.seed),
    }
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str))

    print(f"\nwrote {out}/")
    for name in ("summary.json", "script_mix.csv", "label_coercion.csv",
                 "cross_vertical_straddle.csv", "manual_sample.csv"):
        print(f"  {name}")


if __name__ == "__main__":
    sys.exit(main())
