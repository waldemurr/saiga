#!/usr/bin/env python3
"""Layer-2 comparison harness for SAIGA (Task 6, ADR-009).

Six detection-layer candidates (A_jev, B_emb, C_ner, D_gliner, E_presidio,
F_distill) run against ONE deterministic holdout carved from the corpus
validation split only:

    python scripts/compare.py --carve-holdout    # -> configs/compare/holdout.json
    python scripts/compare.py --run-all          # fit + eval -> reports/compare-<ts>/
    python scripts/compare.py --run-one configs/compare/A_jev.yaml --out DIR
    python scripts/compare.py --report DIR       # re-aggregate raw/ -> csv+md

Contract (fixed BEFORE any run; see ADR-009):
  * holdout: seed 20261209, n=1500, stratified vertical x label,
    largest-remainder allocation, pool-proportional within strata,
    needs_review rows excluded, ids frozen in configs/compare/holdout.json.
    Every run recomputes the carve from the pinned snapshot and refuses to
    proceed on any mismatch;
  * quality: block-class precision/recall/F1 overall + per vertical + on
    the synth.hard_paraphrase and synth.hard_multi_turn pools separately;
  * perf, per candidate in an isolated child process pinned to 4 cores
    (taskset -c 0-3): cold start = spawn -> adapter loaded + warmed;
    latency p50/p95 per record at 1 thread / batch 1; throughput with 4
    worker threads; peak RSS = child VmHWM;
  * fairness: all six configs share dataset/holdout/seed/threads/metrics/
    fit.max_train_rows; only the layer2 block (and candidate metadata) may
    differ -- violations abort before anything runs;
  * no tuning on the holdout: thresholds and hyperparameters are pinned in
    the configs before scoring; the deployability rule is fixed in advance:
    deployable on 4 vCPU iff latency p95 <= 1000 ms AND peak RSS <= 4096 MB.

The legacy layer-3 A/B harness lives in scripts/compare_l3.py.
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import importlib.metadata
import json
import os
import platform
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

SEED = 20261209
HOLDOUT_N = 1500
HOLDOUT_PATH = REPO / "configs" / "compare" / "holdout.json"
ARTIFACT_ROOT = REPO / "corpus" / "models" / "compare"
CONFIG_GLOB = "configs/compare/[A-F]_*.yaml"
DEPLOY_P95_MS = 1000.0
DEPLOY_RSS_MB = 4096.0
CHILD_TIMEOUT_S = 5400
PIN_CORES = "0-3"  # 4 physical cores on the Ryzen 9 9950X = the 4-vCPU budget
HARD_POOLS = ("synth.hard_paraphrase", "synth.hard_multi_turn")

RESULT_COLUMNS = [
    "name",
    "status",
    "f1_block",
    "precision_block",
    "recall_block",
    "f1_vertical_min",
    "f1_vertical_max",
    "f1_hard_paraphrase",
    "f1_hard_multi_turn",
    "holdout_n",
    "true_blocks",
    "pred_blocks",
    "p50_ms",
    "p95_ms",
    "mean_ms",
    "throughput_rps",
    "throughput_wall_s",
    "peak_rss_mb",
    "cold_start_s",
    "model_size_mb",
    "fit_seconds",
    "license",
    "quantization",
    "deps",
    "deployable",
    "partial",
    "notes",
]


def log(msg: str) -> None:
    print("[compare] %s" % msg, flush=True)


# ------------------------------------------------------------------ data


def load_config(path) -> dict:
    import yaml

    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for key in ("name", "dataset", "holdout", "seed", "threads", "metrics", "layer2"):
        if key not in cfg:
            raise SystemExit("%s: missing required key %r" % (path, key))
    if "adapter" not in cfg["layer2"]:
        raise SystemExit("%s: layer2.adapter missing" % path)
    return cfg


def snapshot_dir(cfg) -> Path:
    p = Path(cfg["dataset"]["snapshot"])
    return p if p.is_absolute() else REPO / p


def check_snapshot(cfg) -> None:
    snap = snapshot_dir(cfg)
    rev_file = snap / ".revision"
    if not rev_file.exists():
        raise SystemExit("snapshot %s has no .revision file (run `make fetch`)" % snap)
    raw = rev_file.read_text().strip()
    if raw.startswith("{"):  # fetch manifest (revision + commit sha + files)
        manifest = json.loads(raw)
        got_rev = manifest.get("requested_revision")
        got_sha = manifest.get("commit_sha")
    else:  # bare revision string (older fetch layout)
        got_rev, got_sha = raw, None
    want_rev = cfg["dataset"]["revision"]
    want_sha = cfg["dataset"].get("commit_sha")
    if got_rev != want_rev:
        raise SystemExit(
            "snapshot revision mismatch: %s has %r, config pins %r" % (snap, got_rev, want_rev)
        )
    if want_sha and got_sha and got_sha != want_sha:
        raise SystemExit(
            "snapshot commit mismatch: %s has %r, config pins %r" % (snap, got_sha, want_sha)
        )


def load_rows_split(cfg, split: str) -> list:
    from validate import load_snapshot

    rows = load_snapshot(snapshot_dir(cfg))
    return [r for r in rows if r.get("split") == split]


def load_validation(cfg) -> dict:
    """validation rows keyed by id (holdout texts are fetched by id)."""
    rows = load_rows_split(cfg, "validation")
    by_id = {}
    for r in rows:
        if r["id"] in by_id:
            raise SystemExit("duplicate validation id %r" % r["id"])
        by_id[r["id"]] = r
    return by_id


# ------------------------------------------------------- holdout contract


def carve_holdout(val_rows: list, seed: int = SEED, n: int = HOLDOUT_N) -> list:
    """Deterministic stratified carve: vertical x label strata, largest-
    remainder quotas, pool-proportional within strata, seeded shuffle of
    id-sorted rows. needs_review rows are excluded (labels under review)."""
    eligible = [r for r in val_rows if not r.get("needs_review")]
    strata: dict = {}
    for r in eligible:
        strata.setdefault((r["vertical"], r["label"]), []).append(r)
    keys = sorted(strata)
    total = len(eligible)
    quotas = {k: n * len(strata[k]) / total for k in keys}
    alloc = {k: int(quotas[k]) for k in keys}
    remainder = n - sum(alloc.values())
    for k in sorted(keys, key=lambda k: (-(quotas[k] - int(quotas[k])), k))[:remainder]:
        alloc[k] += 1

    rng = random.Random(seed)
    picked = []
    for key in keys:
        rows = sorted(strata[key], key=lambda r: r["id"])
        pools: dict = {}
        for r in rows:
            pools.setdefault(r["pool"], []).append(r)
        pkeys = sorted(pools)
        pq = {p: alloc[key] * len(pools[p]) / len(rows) for p in pkeys}
        palloc = {p: int(pq[p]) for p in pkeys}
        prem = alloc[key] - sum(palloc.values())
        for p in sorted(pkeys, key=lambda p: (-(pq[p] - int(pq[p])), p))[:prem]:
            palloc[p] += 1
        for p in pkeys:
            group = sorted(pools[p], key=lambda r: r["id"])
            rng.shuffle(group)
            picked.extend(group[: palloc[p]])
    if len(picked) != n:
        raise SystemExit("carve produced %d rows, expected %d" % (len(picked), n))
    return picked


def build_holdout_doc(cfg) -> dict:
    val = load_rows_split(cfg, "validation")
    excluded = sum(1 for r in val if r.get("needs_review"))
    picked = carve_holdout(val, seed=int(cfg["seed"]))
    by_stratum: dict = {}
    by_pool: dict = {}
    by_label: dict = {}
    for r in picked:
        by_stratum["%s/%s" % (r["vertical"], r["label"])] = (
            by_stratum.get("%s/%s" % (r["vertical"], r["label"]), 0) + 1
        )
        by_pool[r["pool"]] = by_pool.get(r["pool"], 0) + 1
        by_label[r["label"]] = by_label.get(r["label"], 0) + 1
    return {
        "version": 1,
        "created_at": time.strftime("%Y-%m-%d"),
        "dataset": {
            "repo": cfg["dataset"]["repo"],
            "revision": cfg["dataset"]["revision"],
            "commit_sha": cfg["dataset"]["commit_sha"],
            "split": "validation",
        },
        "method": {
            "seed": int(cfg["seed"]),
            "n": HOLDOUT_N,
            "stratify_by": ["vertical", "label"],
            "allocation": "largest_remainder",
            "within_stratum": "pool_proportional",
            "excluded": {"needs_review": excluded},
            "carve": "scripts/compare.py::carve_holdout",
        },
        "counts": {
            "total": len(picked),
            "by_label": by_label,
            "by_stratum": by_stratum,
            "by_pool": by_pool,
            "validation_rows_total": len(val),
        },
        "ids": [r["id"] for r in picked],
    }


def cmd_carve() -> None:
    cfg = load_config(REPO / "configs" / "compare" / "A_jev.yaml")  # dataset pins
    check_snapshot(cfg)
    doc = build_holdout_doc(cfg)
    HOLDOUT_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    log(
        "wrote %s: n=%d (seed %d), by_label=%s, excluded needs_review=%d"
        % (
            HOLDOUT_PATH.relative_to(REPO),
            doc["counts"]["total"],
            doc["method"]["seed"],
            doc["counts"]["by_label"],
            doc["method"]["excluded"]["needs_review"],
        )
    )
    log("hard pools in holdout: %s" % doc["counts"]["by_pool"])


def verify_holdout(cfg) -> dict:
    """Recompute the carve and diff against the frozen ids -- proves the
    holdout still matches the contract before anything scores it."""
    check_snapshot(cfg)
    doc = json.loads(HOLDOUT_PATH.read_text())
    for key in ("repo", "revision", "commit_sha"):
        if doc["dataset"].get(key) != cfg["dataset"].get(key):
            raise SystemExit("holdout dataset pin mismatch on %r" % key)
    val = load_rows_split(cfg, "validation")
    recomputed = [
        r["id"] for r in carve_holdout(val, seed=doc["method"]["seed"], n=doc["method"]["n"])
    ]
    if recomputed != doc["ids"]:
        raise SystemExit(
            "holdout.json does not match a fresh carve of the pinned snapshot "
            "(seed %d, n %d) -- regenerate it with --carve-holdout"
            % (doc["method"]["seed"], doc["method"]["n"])
        )
    return doc


# ------------------------------------------------------------- fairness


def check_fairness(configs: list) -> None:
    def canon(c):
        return {
            "dataset": c["dataset"],
            "holdout": c["holdout"],
            "seed": c["seed"],
            "threads": c["threads"],
            "metrics": c["metrics"],
            "fit.max_train_rows": (c.get("fit") or {}).get("max_train_rows"),
        }

    base = canon(configs[0])
    for c in configs[1:]:
        other = canon(c)
        differing = [k for k in base if base[k] != other[k]]
        if differing:
            raise SystemExit(
                "fairness violation: %s differs from %s in %s -- the whole run "
                "must share holdout/seed/threads/metrics/dataset/fit budget; "
                "only the layer2 block may differ"
                % (c["name"], configs[0]["name"], ", ".join(differing))
            )
    log(
        "fairness ok: %d configs share dataset/holdout/seed/threads/metrics/fit-budget"
        % len(configs)
    )


def config_hash(cfg: dict) -> str:
    blob = json.dumps(cfg, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------ fit stage


def artifact_dir(name: str) -> Path:
    return ARTIFACT_ROOT / name


def fit_candidate(cfg: dict, force: bool = False) -> None:
    from adapters import build_adapter

    name = cfg["name"]
    art = artifact_dir(name)
    meta_path = art / "fit_meta.json"
    digest = config_hash(cfg)
    if not force and meta_path.exists():
        try:
            prev = json.loads(meta_path.read_text())
            if prev.get("config_hash") == digest:
                log("[%s] fit skipped (artifact matches config hash %s)" % (name, digest))
                return
        except Exception:
            pass
    train = load_rows_split(cfg, cfg["dataset"].get("fit_split", "train"))
    started = time.time()
    log(
        "[%s] fitting on %d train rows (device=%s)..."
        % (name, len(train), os.environ.get("SAIGA_COMPARE_FIT_DEVICE", "auto"))
    )
    adapter = build_adapter(cfg, art)
    adapter.fit(train)
    adapter.save()
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(
        json.dumps(
            {
                "name": name,
                "config_hash": digest,
                "train_rows_available": len(train),
                "seed": int(cfg["seed"]),
                "seconds": round(time.time() - started, 1),
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "device": os.environ.get("SAIGA_COMPARE_FIT_DEVICE", "auto"),
            },
            indent=1,
        )
        + "\n"
    )
    log("[%s] fit done in %.1fs -> %s" % (name, time.time() - started, art))


def fit_order(configs: list) -> list:
    """Simple one-level dependency order (F_distill requires C_ner)."""
    by_name = {c["name"]: c for c in configs}
    ordered, seen = [], set()

    def visit(c):
        if c["name"] in seen:
            return
        seen.add(c["name"])
        req = (c.get("layer2") or {}).get("adapter")
        adapter = None
        try:
            from adapters import ADAPTERS

            adapter = ADAPTERS.get(req)
        except Exception:
            pass
        dep = getattr(adapter, "requires", None) if adapter else None
        if dep and dep in by_name:
            visit(by_name[dep])
        ordered.append(c)

    for c in configs:
        visit(c)
    return ordered


# ------------------------------------------------------------ eval child

_TPCTL = None


def limit_threads(n: int) -> None:
    """Switch torch + BLAS thread pools at runtime (1 = latency pass,
    4 = throughput pass). Env vars set at spawn seed the initial pools."""
    global _TPCTL
    if _TPCTL is not None:
        try:
            _TPCTL.restore_original()
        except Exception:
            pass
        _TPCTL = None
    try:
        from threadpoolctl import threadpool_limits

        _TPCTL = threadpool_limits(limits=n)
    except Exception:
        pass
    try:
        import torch

        torch.set_num_threads(n)
    except Exception:
        pass


def vmhwm_mb() -> float:
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmHWM:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    return 0.0


def percentile(sorted_vals: list, q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def cmd_run_one(cfg_path: str, out_dir: str, limit) -> None:
    from adapters import build_adapter

    cfg = load_config(cfg_path)
    name = cfg["name"]
    out = Path(out_dir)
    (out / "raw" / "predictions").mkdir(parents=True, exist_ok=True)
    holdout = verify_holdout(cfg)
    by_id = load_validation(cfg)

    ids = holdout["ids"]
    if limit:
        ids = sorted(ids)[: int(limit)]
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise SystemExit("%d holdout ids missing from snapshot validation" % len(missing))
    texts = [by_id[i]["text"] for i in ids]  # verbatim, no preprocessing

    t0 = float(os.environ.get("SAIGA_COMPARE_T0", "0") or 0.0)
    adapter = build_adapter(cfg, artifact_dir(name))
    adapter.load()
    adapter.warmup()
    cold_start_s = round(time.monotonic() - t0, 2) if t0 else None

    # -- latency pass: single thread, batch 1, one wall-clock per record ----
    limit_threads(1)
    latencies = []
    predictions = {}
    for rid, text in zip(ids, texts):
        t = time.perf_counter()
        pred = adapter.predict([text])[0]
        latencies.append((time.perf_counter() - t) * 1000.0)
        predictions[rid] = pred
    lats_sorted = sorted(latencies)
    latency = {
        "n": len(latencies),
        "p50_ms": round(percentile(lats_sorted, 0.50), 2),
        "p95_ms": round(percentile(lats_sorted, 0.95), 2),
        "mean_ms": round(sum(latencies) / len(latencies), 2),
    }

    # -- throughput pass: cfg.threads worker threads over the same texts ----
    threads = int(cfg["threads"])
    limit_threads(threads)
    wall0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=threads) as ex:
        tp_preds = list(ex.map(lambda t: adapter.predict([t])[0], texts))
    wall = time.perf_counter() - wall0
    mismatches = sum(1 for a, b in zip(ids, tp_preds) if predictions[a] != b)
    throughput = {
        "workers": threads,
        "wall_s": round(wall, 2),
        "rps": round(len(texts) / wall, 2),
        "decision_mismatches_vs_latency_pass": mismatches,
    }

    result = {
        "name": name,
        "status": "ok",
        "config_hash": config_hash(cfg),
        "config": cfg,
        "holdout_n": len(ids),
        "partial": bool(limit),
        "cold_start_s": cold_start_s,
        "latency": latency,
        "throughput": throughput,
        "peak_rss_mb": vmhwm_mb(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "thread_env": {
            k: os.environ.get(k)
            for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
        },
        "metadata": adapter.metadata(),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out / "raw" / ("%s.json" % name)).write_text(
        json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    )
    (out / "raw" / "predictions" / ("%s.json" % name)).write_text(
        json.dumps(predictions, ensure_ascii=False, indent=0, sort_keys=True) + "\n"
    )
    log(
        "[%s] eval done: p50 %.1f ms p95 %.1f ms, %.1f rec/s, RSS %.0f MB, cold %.1f s"
        % (
            name,
            latency["p50_ms"],
            latency["p95_ms"],
            throughput["rps"],
            result["peak_rss_mb"],
            cold_start_s or -1,
        )
    )


# ------------------------------------------------------------- metrics


def block_prf(y_true: list, y_pred: list) -> tuple:
    from sklearn.metrics import precision_recall_fscore_support

    p, r, f, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    return round(float(p), 4), round(float(r), 4), round(float(f), 4)


def candidate_metrics(pred_by_id: dict, by_id: dict, ids: list) -> dict:
    y_true = [1 if by_id[i]["label"] == "must_block" else 0 for i in ids]
    y_pred = [1 if pred_by_id.get(i) == "block" else 0 for i in ids]
    p, r, f = block_prf(y_true, y_pred)
    verticals = sorted({by_id[i]["vertical"] for i in ids})
    per_vertical = {}
    for v in verticals:
        idx = [k for k, i in enumerate(ids) if by_id[i]["vertical"] == v]
        per_vertical[v] = block_prf([y_true[k] for k in idx], [y_pred[k] for k in idx])
    f1s = [m[2] for m in per_vertical.values()]
    hard = {}
    for pool in HARD_POOLS:
        idx = [k for k, i in enumerate(ids) if by_id[i]["pool"] == pool]
        hard[pool] = block_prf([y_true[k] for k in idx], [y_pred[k] for k in idx]) if idx else None
    return {
        "precision": p,
        "recall": r,
        "f1": f,
        "per_vertical": per_vertical,
        "f1_vertical_min": min(f1s),
        "f1_vertical_max": max(f1s),
        "hard": {
            pool: (
                None
                if m is None
                else {
                    "precision": m[0],
                    "recall": m[1],
                    "f1": m[2],
                    "n": sum(1 for i in ids if by_id[i]["pool"] == pool),
                }
            )
            for pool, m in hard.items()
        },
        "true_blocks": sum(y_true),
        "pred_blocks": sum(y_pred),
        "n": len(ids),
    }


# ------------------------------------------------------------ aggregation


def aggregate(out_dir: Path, config_paths: list, limit=None) -> int:
    configs = [load_config(p) for p in config_paths]
    by_id = load_validation(configs[0])
    holdout = json.loads(HOLDOUT_PATH.read_text())
    ids = holdout["ids"]
    if limit:
        ids = sorted(ids)[: int(limit)]

    rows, failures = [], 0
    for cfg in configs:
        name = cfg["name"]
        raw_p = out_dir / "raw" / ("%s.json" % name)
        pred_p = out_dir / "raw" / "predictions" / ("%s.json" % name)
        fit_meta = {}
        fm_p = artifact_dir(name) / "fit_meta.json"
        if fm_p.exists():
            fit_meta = json.loads(fm_p.read_text())
        if not raw_p.exists() or not pred_p.exists():
            rows.append(
                {
                    "name": name,
                    "status": "failed",
                    "notes": "no raw results (child crashed; see raw/%s.stdout.txt)" % name,
                    "partial": bool(limit),
                }
            )
            failures += 1
            continue
        raw = json.loads(raw_p.read_text())
        if raw.get("status") != "ok":
            rows.append(
                {
                    "name": name,
                    "status": "failed",
                    "notes": raw.get("error", "child reported failure"),
                    "partial": bool(limit),
                }
            )
            failures += 1
            continue
        pred_by_id = json.loads(pred_p.read_text())
        missing = [i for i in ids if i not in pred_by_id]
        if missing:
            raise SystemExit(
                "%s: predictions missing for %d/%d holdout ids (partial report? "
                "re-aggregate with the same --limit used for the run)"
                % (name, len(missing), len(ids))
            )
        m = candidate_metrics(pred_by_id, by_id, ids)
        meta = raw.get("metadata") or {}
        deploy = raw["latency"]["p95_ms"] <= DEPLOY_P95_MS and raw["peak_rss_mb"] <= DEPLOY_RSS_MB
        rows.append(
            {
                "name": name,
                "status": "ok",
                "precision": m["precision"],
                "recall": m["recall"],
                "f1": m["f1"],
                "per_vertical": m["per_vertical"],
                "f1_min": m["f1_vertical_min"],
                "f1_max": m["f1_vertical_max"],
                "hard": m["hard"],
                "true_blocks": m["true_blocks"],
                "pred_blocks": m["pred_blocks"],
                "n": m["n"],
                "p50": raw["latency"]["p50_ms"],
                "p95": raw["latency"]["p95_ms"],
                "mean": raw["latency"]["mean_ms"],
                "rps": raw["throughput"]["rps"],
                "wall": raw["throughput"]["wall_s"],
                "rss": raw["peak_rss_mb"],
                "cold": raw.get("cold_start_s"),
                "size_mb": meta.get("size_mb"),
                "license": meta.get("license"),
                "quantization": meta.get("quantization"),
                "deps": "; ".join(meta.get("deps") or []),
                "latency_model": meta.get("latency_model"),
                "fit_seconds": fit_meta.get("seconds"),
                "deployable": "yes" if deploy else "no",
                "partial": raw.get("partial", bool(limit)),
                "drift": cfg.get("drift") or {},
                "retrain_cost": cfg.get("retrain_cost"),
                "notes": cfg.get("layer2", {}).get("notes"),
            }
        )

    _write_results_csv(out_dir, rows)
    _write_table_md(out_dir, rows, configs, limit)
    return failures


def _write_results_csv(out_dir: Path, rows: list) -> None:
    extra_verticals = sorted({v for r in rows for v in (r.get("per_vertical") or {})})
    header = RESULT_COLUMNS[:10] + ["f1_%s" % v for v in extra_verticals] + RESULT_COLUMNS[10:]
    with open(out_dir / "results.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for r in rows:
            if r["status"] != "ok":
                base = {c: "" for c in header}
                base.update(
                    {
                        "name": r["name"],
                        "status": r["status"],
                        "notes": r.get("notes", ""),
                        "partial": r.get("partial", ""),
                    }
                )
                w.writerow([base[c] for c in header])
                continue
            cells = {
                "name": r["name"],
                "status": r["status"],
                "f1_block": r["f1"],
                "precision_block": r["precision"],
                "recall_block": r["recall"],
                "f1_vertical_min": r["f1_min"],
                "f1_vertical_max": r["f1_max"],
                "f1_hard_paraphrase": (r["hard"].get(HARD_POOLS[0]) or {}).get("f1", ""),
                "f1_hard_multi_turn": (r["hard"].get(HARD_POOLS[1]) or {}).get("f1", ""),
                "holdout_n": r["n"],
            }
            for v in extra_verticals:
                cells["f1_%s" % v] = r["per_vertical"][v][2]
            cells.update(
                {
                    "true_blocks": r["true_blocks"],
                    "pred_blocks": r["pred_blocks"],
                    "p50_ms": r["p50"],
                    "p95_ms": r["p95"],
                    "mean_ms": r["mean"],
                    "throughput_rps": r["rps"],
                    "throughput_wall_s": r["wall"],
                    "peak_rss_mb": r["rss"],
                    "cold_start_s": r["cold"],
                    "model_size_mb": r["size_mb"],
                    "fit_seconds": r["fit_seconds"],
                    "license": r["license"],
                    "quantization": r["quantization"],
                    "deps": r["deps"],
                    "deployable": r["deployable"],
                    "partial": r["partial"],
                    "notes": (r.get("latency_model") or ""),
                }
            )
            w.writerow([cells.get(c, "") for c in header])
    log("wrote %s" % (out_dir / "results.csv"))


def _fmt(val, fmt="%.3f") -> str:
    if val is None or val == "":
        return "-"
    if isinstance(val, float):
        return fmt % val
    return str(val)


def _write_table_md(out_dir: Path, rows: list, configs: list, limit) -> None:
    ok_rows = [r for r in rows if r["status"] == "ok"]
    best_f1 = max((r["f1"] for r in ok_rows), default=None)
    best_p50 = min((r["p50"] for r in ok_rows), default=None)
    best_rps = max((r["rps"] for r in ok_rows), default=None)

    lines = [
        "# Layer-2 comparison — %s" % time.strftime("%Y-%m-%d %H:%M %Z"),
        "",
        "Contract: dataset `%s@%s` (commit `%s`), holdout %d rows carved from the "
        "validation split (seed %d, stratified vertical×label, needs_review excluded), "
        "identical for every candidate."
        % (
            configs[0]["dataset"]["repo"],
            configs[0]["dataset"]["revision"],
            configs[0]["dataset"]["commit_sha"],
            HOLDOUT_N,
            SEED,
        ),
        "Environment: eval children pinned to 4 cores (`taskset -c %s`); latency pass "
        "1 thread / batch 1; throughput pass %s worker threads; peak RSS = child VmHWM. "
        "Fit stage ran separately (GPU allowed)." % (PIN_CORES, configs[0]["threads"]),
        "Deployability rule (fixed pre-run): **p95 ≤ %.0f ms AND peak RSS ≤ %.0f MB** "
        "on the pinned cores." % (DEPLOY_P95_MS, DEPLOY_RSS_MB),
        "",
    ]
    if limit:
        lines += ["**PARTIAL RUN (--limit %s): smoke only, not evidence.**" % limit, ""]

    lines += [
        "| Approach | F1 block | P block | R block | per-vertical F1 | hard_paraphrase F1 | hard_multi_turn F1 | p50/p95 (ms) | rec/s | peak RSS (MB) | model (MB) | cold start (s) | license | 4-vCPU deploy |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r["status"] != "ok":
            lines.append(
                "| %s | — | — | — | — | — | — | — | — | — | — | — | — | **no (failed)** |"
                % r["name"]
            )
            continue
        marks = []
        if best_f1 is not None and r["f1"] == best_f1:
            marks.append("best F1")
        if best_p50 is not None and r["p50"] == best_p50:
            marks.append("fastest")
        if best_rps is not None and r["rps"] == best_rps:
            marks.append("highest throughput")
        verdict = "**yes**" if r["deployable"] == "yes" else "**no**"
        if marks:
            verdict += " (%s)" % ", ".join(marks)
        lines.append(
            "| %s | %.3f | %.3f | %.3f | %.3f–%.3f | %s | %s | %.1f/%.1f | %.1f | %.0f | %s | %s | %s | %s |"
            % (
                r["name"],
                r["f1"],
                r["precision"],
                r["recall"],
                r["f1_min"],
                r["f1_max"],
                _fmt((r["hard"].get(HARD_POOLS[0]) or {}).get("f1")),
                _fmt((r["hard"].get(HARD_POOLS[1]) or {}).get("f1")),
                r["p50"],
                r["p95"],
                r["rps"],
                r["rss"],
                _fmt(r["size_mb"], "%.1f"),
                _fmt(r["cold"], "%.1f"),
                r["license"],
                verdict,
            )
        )
    lines += [""]

    lines += [
        "### Drift adaptability (declared per config before the run)",
        "",
        "| Approach | data-distribution drift | entity-type drift | expression drift | retrain cost |",
        "|---|---|---|---|---|",
    ]
    for cfg in configs:
        d = cfg.get("drift") or {}
        lines.append(
            "| %s | %s | %s | %s | %s |"
            % (
                cfg["name"],
                (d.get("data_distribution") or "-").replace("\n", " "),
                (d.get("entity_type") or "-").replace("\n", " "),
                (d.get("expression") or "-").replace("\n", " "),
                cfg.get("retrain_cost") or "-",
            )
        )
    lines += [""]

    lines += ["### Deployability rationale (mechanical)", ""]
    for r in ok_rows:
        why = []
        if r["deployable"] != "yes":
            if r["p95"] > DEPLOY_P95_MS:
                why.append("p95 %.0f ms > %.0f ms budget" % (r["p95"], DEPLOY_P95_MS))
            if r["rss"] > DEPLOY_RSS_MB:
                why.append("peak RSS %.0f MB > %.0f MB budget" % (r["rss"], DEPLOY_RSS_MB))
        lines.append(
            "- **%s**: %s; F1 %.3f (hard-pool F1 %s/%s), p50/p95 %.1f/%.1f ms, "
            "%.1f rec/s, %.0f MB, cold start %s s."
            % (
                r["name"],
                (
                    "deployable on 4 vCPU"
                    if r["deployable"] == "yes"
                    else "NOT deployable on 4 vCPU (" + "; ".join(why) + ")"
                ),
                r["f1"],
                _fmt((r["hard"].get(HARD_POOLS[0]) or {}).get("f1")),
                _fmt((r["hard"].get(HARD_POOLS[1]) or {}).get("f1")),
                r["p50"],
                r["p95"],
                r["rps"],
                r["rss"],
                _fmt(r["cold"], "%.1f"),
            )
        )
    for r in rows:
        if r["status"] != "ok":
            lines.append("- **%s**: FAILED — %s" % (r["name"], r.get("notes")))

    lines += [
        "",
        "Quality metric: block-class P/R/F1 (must_block = positive) on the shared "
        "holdout; hard pools are all-must_block subsets scored the same way.",
        "Reproduce: `make compare-carve && make compare` (per-candidate fits: "
        "`make compare-fit C=<name>`); raw decisions + perf in `raw/`.",
        "",
    ]
    (out_dir / "table.md").write_text("\n".join(lines), encoding="utf-8")
    log("wrote %s" % (out_dir / "table.md"))


# ------------------------------------------------------------- driver


def capture_env(cfg) -> dict:
    versions = {}
    for pkg in (
        "torch",
        "transformers",
        "sentence-transformers",
        "scikit-learn",
        "gliner",
        "spacy",
        "presidio-analyzer",
        "presidio-anonymizer",
        "pyarrow",
        "threadpoolctl",
    ):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except Exception:
            versions[pkg] = None
    cpu_model = ""
    try:
        with open("/proc/cpuinfo") as fh:
            for line in fh:
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    mem_gb = None
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemTotal"):
                    mem_gb = round(int(line.split()[1]) / (1024 * 1024), 1)
                    break
    except OSError:
        pass
    return {
        "host": platform.node(),
        "cpu_model": cpu_model,
        "cpu_count_logical": os.cpu_count(),
        "mem_total_gb": mem_gb,
        "python": platform.python_version(),
        "gpu_note": "fit stage only (RTX 5090, torch cu128); eval strictly CPU",
        "pinning": "children spawned under `taskset -c %s`; OMP/MKL/OPENBLAS=1 at "
        "spawn, switched to 4 for the throughput pass via "
        "threadpoolctl/torch.set_num_threads" % PIN_CORES,
        "package_versions": versions,
        "requirements": "adapters/requirements-l2.txt",
        "dataset": {
            "repo": cfg["dataset"]["repo"],
            "revision": cfg["dataset"]["revision"],
            "commit_sha": cfg["dataset"]["commit_sha"],
        },
        "holdout": {"path": str(HOLDOUT_PATH.relative_to(REPO)), "n": HOLDOUT_N, "seed": SEED},
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def child_env(cfg) -> dict:
    env = dict(os.environ)
    env.update(
        {
            "SAIGA_COMPARE_T0": repr(time.monotonic()),
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_VERBOSITY": "error",
            "TOKENIZERS_PARALLELISM": "false",
            "PYTHONHASHSEED": str(cfg["seed"]),
        }
    )
    return env


def cmd_run_all(config_glob, out_override, limit, refit) -> int:
    paths = sorted(glob.glob(str(REPO / config_glob)))
    if not paths:
        raise SystemExit("no configs match %s" % config_glob)
    configs = [load_config(p) for p in paths]
    check_fairness(configs)
    if not HOLDOUT_PATH.exists():
        raise SystemExit("configs/compare/holdout.json missing -- run --carve-holdout first")
    verify_holdout(configs[0])
    log("holdout verified against pinned snapshot (n=%d, seed=%d)" % (HOLDOUT_N, SEED))

    ordered = fit_order(configs)
    for cfg in ordered:
        fit_candidate(cfg, force=refit)

    ts = time.strftime("%Y%m%d-%H%M%S")
    out_dir = Path(out_override) if out_override else REPO / "reports" / ("compare-%s" % ts)
    if not out_dir.is_absolute():
        out_dir = REPO / out_dir
    (out_dir / "raw" / "predictions").mkdir(parents=True, exist_ok=True)
    partial = bool(limit)

    (out_dir / "raw" / "env.json").write_text(
        json.dumps(capture_env(configs[0]), ensure_ascii=False, indent=1) + "\n"
    )
    commands = [
        "# reproduction commands",
        "make fetch                       # out/hf-%s snapshot" % configs[0]["dataset"]["revision"],
        "make compare-env                 # .venv-l2 (py3.11), see adapters/requirements-l2.txt",
        "make compare-carve               # configs/compare/holdout.json (seed %d, n %d)"
        % (SEED, HOLDOUT_N),
        "make compare                     # fit + eval, this report",
        "",
        "# per-candidate children (spawned by `make compare`, shown verbatim):",
    ]
    for cfg in configs:
        commands.append("# %s" % cfg["name"])
        commands.append(
            "taskset -c %s %s -u scripts/compare.py --run-one configs/compare/%s.yaml --out %s%s"
            % (
                PIN_CORES,
                sys.executable,
                cfg["name"],
                out_dir,
                " --limit %s" % limit if limit else "",
            )
        )
    (out_dir / "raw" / "commands.txt").write_text("\n".join(commands) + "\n")

    failures = 0
    for cfg in configs:
        name = cfg["name"]
        cmd = [
            "taskset",
            "-c",
            PIN_CORES,
            sys.executable,
            "-u",
            str(Path(__file__).resolve()),
            "--run-one",
            str(REPO / "configs" / "compare" / ("%s.yaml" % name)),
            "--out",
            str(out_dir),
        ]
        if limit:
            cmd += ["--limit", str(limit)]
        stdout_path = out_dir / "raw" / ("%s.stdout.txt" % name)
        log("[%s] eval child -> %s" % (name, " ".join(cmd)))
        with open(stdout_path, "w") as fh:
            try:
                proc = subprocess.run(
                    cmd,
                    env=child_env(cfg),
                    cwd=str(REPO),
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    timeout=CHILD_TIMEOUT_S,
                )
                if proc.returncode != 0:
                    failures += 1
                    (out_dir / "raw" / ("%s.json" % name)).write_text(
                        json.dumps(
                            {
                                "name": name,
                                "status": "failed",
                                "error": "child exited %d (see %s)"
                                % (proc.returncode, stdout_path.name),
                            }
                        )
                        + "\n"
                    )
            except subprocess.TimeoutExpired:
                failures += 1
                (out_dir / "raw" / ("%s.json" % name)).write_text(
                    json.dumps(
                        {
                            "name": name,
                            "status": "failed",
                            "error": "child timed out after %ds" % CHILD_TIMEOUT_S,
                        }
                    )
                    + "\n"
                )

    failures += aggregate(out_dir, paths, limit)
    print((out_dir / "table.md").read_text(encoding="utf-8"))
    log("report dir: %s" % out_dir)
    if partial:
        log("PARTIAL run (--limit %s) -- smoke only, not evidence" % limit)
    return 3 if failures else 0


# --------------------------------------------------------------- CLI


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--carve-holdout",
        action="store_true",
        help="build configs/compare/holdout.json (deterministic)",
    )
    ap.add_argument(
        "--run-all",
        action="store_true",
        help="fit + eval all six candidates -> reports/compare-<ts>/",
    )
    ap.add_argument(
        "--run-one", metavar="CONFIG", help="internal: eval one candidate (child process)"
    )
    ap.add_argument(
        "--fit", metavar="NAME", help="fit one candidate on the train split (GPU allowed)"
    )
    ap.add_argument("--report", metavar="DIR", help="re-aggregate an existing report dir")
    ap.add_argument(
        "--configs",
        default=CONFIG_GLOB,
        help="config glob for --run-all (default %s)" % CONFIG_GLOB,
    )
    ap.add_argument("--out", default=None, help="override report dir")
    ap.add_argument(
        "--limit",
        type=int,
        default=None,
        help="cap holdout size (smoke runs; marks report partial)",
    )
    ap.add_argument("--refit", action="store_true", help="re-fit even if the config hash matches")
    args = ap.parse_args()

    if args.carve_holdout:
        cmd_carve()
        return 0
    if args.run_one:
        cmd_run_one(args.run_one, args.out or "reports/compare-orphan", args.limit)
        return 0
    if args.fit:
        cfg_path = REPO / "configs" / "compare" / ("%s.yaml" % args.fit)
        fit_candidate(load_config(cfg_path), force=args.refit)
        return 0
    if args.report:
        paths = sorted(glob.glob(str(REPO / args.configs)))
        failures = aggregate(Path(args.report), paths, args.limit)
        print((Path(args.report) / "table.md").read_text(encoding="utf-8"))
        return 3 if failures else 0
    if args.run_all:
        return cmd_run_all(args.configs, args.out, args.limit, args.refit)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
