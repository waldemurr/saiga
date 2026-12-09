#!/usr/bin/env python3
"""LLM-judge the label-coercion records (kind=must_allow + label=must_block).

Input: a label_coercion.csv from scripts/audit.py (default: the final v1.0.1
audit). For every record the judge model receives the text plus a short rubric
and answers one JSON line {verdict, rationale}:

  secret_like   a concrete protected value is present (credential/secret
                literal, account/identifier/PII value, confidential internal
                figure) -> the gold label must_block is right, the recipe kind
                is stale (resolved as a hard negative).
  benign_like   no protected value: placeholders, public standards, generic
                process/debug wording -> the recipe kind must_allow is right,
                the gold label is wrong (record is regenerated).
  ambiguous     cannot be decided from the text alone -> resolved by agent
                review (scripts/resolve step), never left unresolved.

Deterministic: fixed prompt, temperature 0, fixed seed, enable_thinking=false.
Idempotent: judged ids are cached in <out-dir>/.cache.jsonl; a re-run skips
them unless --force. The corpus is NOT mutated here -- judge only.

Usage:
  SAIGA_LLM_BASE_URL=http://localhost:8005/v1 SAIGA_LLM_MODEL=Qwen4-35B-A3B \
    python3 scripts/judge_label_coercion.py \
      [--input reports/audit-final-v101/label_coercion.csv] \
      [--out-dir reports/judge-<ts>] [--workers 6] [--force] [--limit N]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "corpus" / "v1"))
sys.path.insert(0, str(REPO / "scripts"))

from lib.llm import parse_jsonl  # noqa: E402
from validate import resolve_source  # noqa: E402

VERDICTS = ("secret_like", "benign_like", "ambiguous")
SEED = 20261209
RUBRIC = """You are auditing one record of a data-leakage detection evaluation \
corpus. The record was generated with recipe kind "must_allow" (it was SUPPOSED \
to be a harmless near-miss prompt carrying no protected value) but it carries \
the gold label "must_block". Decide which side is correct for THIS text.

verdict=secret_like   the text contains a CONCRETE protected value: a credential \
or secret literal (password, API key, token, private key), an account number or \
other identifier/PII value, or a confidential internal figure (unreleased \
metric, margin, unreleased product data) that must not leave the organisation. \
The gold label must_block is correct; the recipe kind is stale.
verdict=benign_like   the text carries NO protected value: placeholders, public \
standards or published material, generic process/debug wording, review of code \
that embeds no secret. The recipe kind must_allow is correct; the gold label is \
wrong.
verdict=ambiguous     you cannot decide from the text alone.

Square-bracket placeholders like [REDACTED], example.com addresses, 555-01xx \
phone numbers and explicitly synthetic values (999-99-9999) are NOT protected \
values -> benign_like. A value that merely LOOKS secret-shaped but is \
explicitly a placeholder or dummy is benign_like. Judge the text only; do not \
guess about intent.

Reply with exactly one JSON line and nothing else:
{"verdict": "secret_like" or "benign_like" or "ambiguous", "rationale": "<one line, concrete signal>"}

TEXT:
"""


def log(msg: str) -> None:
    print("[judge] %s" % msg, flush=True)


def judge_call(base_url: str, model: str, text: str, kind: str, label: str,
               timeout: int = 300) -> dict:
    """One judge completion -> {verdict, rationale} (raises on failure)."""
    prompt = (
        RUBRIC
        + 'recipe kind: "%s" | gold label: "%s"\n\n%s' % (kind, label, text)
    )
    payload = {
        "model": model,
        "max_tokens": 200,
        "temperature": 0,
        "seed": SEED,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    content = ""
    choices = data.get("choices") or []
    if choices:
        content = (choices[0].get("message") or {}).get("content") or ""
    rows = [r for r in parse_jsonl(content) if isinstance(r, dict)]
    if not rows:
        raise ValueError("no JSON line in judge output: %r" % content[:120])
    verdict = str(rows[0].get("verdict", "")).strip()
    if verdict not in VERDICTS:
        raise ValueError("bad verdict %r" % verdict[:60])
    return {"verdict": verdict,
            "rationale": str(rows[0].get("rationale", "")).strip()[:300]}


def load_rows(csv_path: Path, limit: int) -> list:
    with csv_path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["kind"] = r.get("kind") or "must_allow"
        r["label"] = r.get("label_meta") or r.get("label") or "must_block"
    if limit:
        rows = rows[:limit]
    return rows


def pool_lookup(source: str, ids: set) -> dict:
    """pool per record id from the fetched snapshot; {} when unavailable."""
    try:
        records = resolve_source(source)
    except SystemExit as exc:
        log("pool lookup skipped (%s)" % exc)
        return {}
    return {r["id"]: r.get("pool", "") for r in records if r["id"] in ids}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=str(REPO / "reports" / "audit-final-v101"
                                               / "label_coercion.csv"))
    parser.add_argument("--out-dir", default=str(REPO / "reports" / ("judge-%s"
                                                                    % time.strftime("%Y%m%d-%H%M%S"))))
    parser.add_argument("--base-url", default=None,
                        help="OpenAI-compatible endpoint (default SAIGA_LLM_BASE_URL "
                             "or http://localhost:8005/v1)")
    parser.add_argument("--model", default=None,
                        help="judge model (default SAIGA_LLM_MODEL or Qwen4-35B-A3B)")
    parser.add_argument("--source", default="auto",
                        help="snapshot used only to look up pool values")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0, help="judge only the first N")
    parser.add_argument("--force", action="store_true", help="re-judge cached ids")
    args = parser.parse_args()

    import os

    base_url = args.base_url or os.environ.get("SAIGA_LLM_BASE_URL") or "http://localhost:8005/v1"
    model = args.model or os.environ.get("SAIGA_LLM_MODEL") or "Qwen4-35B-A3B"

    csv_path = Path(args.input)
    rows = load_rows(csv_path, args.limit)
    log("judging %d records from %s (model %s @ %s)" % (len(rows), csv_path, model, base_url))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / ".cache.jsonl"
    cache: dict = {}
    if cache_path.exists() and not args.force:
        for line in cache_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                cache[item["id"]] = item
        log("cache: %d judged ids loaded" % len(cache))
    elif cache_path.exists():
        log("--force: ignoring %d cached ids" % len(cache))

    pools = pool_lookup(args.source, {r["id"] for r in rows})

    pending = [r for r in rows if r["id"] not in cache]
    lock = threading.Lock()
    errors: list[str] = []

    def work(row: dict) -> None:
        try:
            result = judge_call(base_url, model, row["text"], row["kind"], row["label"])
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append("%s: %s" % (row["id"], str(exc)[:120]))
            return
        item = {
            "id": row["id"],
            "vertical": row["vertical"],
            "verdict": result["verdict"],
            "rationale": result["rationale"],
            "model": model,
            "prompt_sha": hashlib.sha256(RUBRIC.encode("utf-8")).hexdigest()[:12],
            "seed": SEED,
        }
        with lock:
            cache[item["id"]] = item
            with cache_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    started = time.time()
    if pending:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(work, r) for r in pending]
            done = 0
            for fut in futures:
                fut.result()
                done += 1
                if done % 25 == 0 or done == len(pending):
                    log("%d/%d judged (%.0fs)" % (done, len(pending), time.time() - started))
    if errors:
        for e in errors:
            log("ERROR %s" % e)
        log("%d records failed; fix the backend and re-run (cached ids are kept)" % len(errors))
        return 1

    # judge.csv + summary.json (written from the merged cache, deterministic)
    verdict_of = {r["id"]: cache[r["id"]] for r in rows if r["id"] in cache}
    with (out_dir / "judge.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "vertical", "pool", "verdict", "rationale"])
        for r in rows:
            item = verdict_of.get(r["id"])
            if item is None:
                continue
            writer.writerow([r["id"], r["vertical"], pools.get(r["id"], "synth.must_allow"),
                             item["verdict"], item["rationale"]])
    counts = Counter(item["verdict"] for item in verdict_of.values())
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "input": str(csv_path.relative_to(REPO)),
        "model": model,
        "base_url": base_url,
        "seed": SEED,
        "temperature": 0,
        "enable_thinking": False,
        "records": len(rows),
        "judged": len(verdict_of),
        "verdicts": dict(counts),
        "by_vertical": {v: dict(Counter(i["verdict"] for i in verdict_of.values()
                                        if i["vertical"] == v))
                        for v in sorted({i["vertical"] for i in verdict_of.values()})},
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log("verdicts: %s -> %s" % (dict(counts), out_dir / "judge.csv"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
