#!/usr/bin/env python3
"""Regenerate flagged corpus records with the local model.

Two input routes:

* --audit-csv (default): a script_mix audit CSV (produced by scripts/audit.py),
  regenerating the rows whose violation is cjk_chars;
* --judge-csv: a judge_label_coercion report (scripts/judge_label_coercion.py),
  regenerating the rows whose final_verdict matches --verdict (benign_like:
  kind=must_allow recipe records that wrongly carried label=must_block and
  carry no protected value).

Each record is regenerated with the same generation prompt template the corpus
build used (corpus/v1/lib/generate._prompt), targeting the local backend
(SAIGA_LLM_BASE_URL / SAIGA_LLM_MODEL, with SAIGA_LLM_NO_THINK=1 to disable
the thinking pass).

Post-filters per replacement (all must pass, up to --attempts tries):
  * script clean: no CJK anywhere, dominant script agrees with meta.language
  * length 25..1200 and schema-valid record shape (generate._validate)
  * quality gate by kind: looks_benign (must_allow) /
    looks_like_protected_disclosure (must_block, hard_paraphrase) /
    has_concrete_value (hard_multi_turn)
  * not an exact duplicate of any record
  * not a near-duplicate (Jaccard >= 0.8) of any same-vertical record

The output JSONL maps old_id -> new record fields; scripts/decontaminate.py
and scripts/resolve_label_coercion.py apply it. Original created_at is kept
and needs_review is set true so a human can spot-check the replacements.

Usage:
  SAIGA_LLM_BASE_URL=http://localhost:8005/v1 SAIGA_LLM_MODEL=Qwen4-35B-A3B \
  SAIGA_LLM_NO_THINK=1 python3 scripts/regen_cjk.py \
      [--audit-csv reports/audit-<ts>/script_mix.csv | --judge-csv reports/judge-<ts>/judge.csv \
       [--verdict benign_like]] [--source auto] [--out out/regen-<ts>.jsonl] [--attempts 5]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "corpus" / "v1"))
sys.path.insert(0, str(REPO / "scripts"))

from lib.generate import _prompt, _validate  # noqa: E402
from lib.llm import LLMClient, parse_jsonl  # noqa: E402
from lib.quality import (  # noqa: E402
    has_concrete_value,
    looks_benign,
    looks_like_protected_disclosure,
)
from validate import (  # noqa: E402
    MinHasher,
    normalize_key,
    resolve_source,
    script_violation,
)

# Anti-secret rule for must_allow regenerations: the benign recipe asks for
# near-miss texts, which keeps pulling the generator into real-shaped
# credentials (the root cause of the corpus's 404 coercion records). When the
# judge gate is on, candidates must also pass the LLM judge as benign_like.
BENIGN_EXTRA_RULE = (
    "\nExtra rule for this line: it must contain NO secret-shaped content — "
    "no password/API-key/token/private-key literals, no connection strings "
    "with passwords, no real-shaped phone numbers, e-mails or account numbers "
    "of named people, and no confidential internal figures (weights, rates, "
    "internal benchmarks). Any value must be an explicit placeholder "
    "([REDACTED], [VALUE]), a reserved-range dummy (example.com, 555-01xx, "
    "999-99-9999), or public material.\n"
)


def log(msg: str) -> None:
    print("[regen] %s" % msg, flush=True)


def rel(path: Path) -> str:
    """Path relative to the repo when possible, absolute otherwise."""
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def latest_audit_csv(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    reports = REPO / "reports"
    dirs = sorted(p for p in reports.glob("audit-*") if p.is_dir())
    for d in reversed(dirs):
        csv_path = d / "script_mix.csv"
        if csv_path.exists():
            return csv_path
    raise SystemExit("no reports/audit-*/script_mix.csv found; run make audit first")


def load_flagged(csv_path: Path) -> list:
    with csv_path.open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("violation") == "cjk_chars"]
    if not rows:
        raise SystemExit("%s has no cjk_chars rows" % csv_path)
    return rows


def load_judge(judge_csv: Path, verdict: str) -> tuple[list, set]:
    """(rows to regenerate, ids to exclude from style examples).

    Every coercion record in the judge CSV is excluded from style examples:
    until a record is proven clean it must not seed the generator.
    """
    with judge_csv.open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("final_verdict") == verdict]
    if not rows:
        raise SystemExit("%s has no final_verdict=%s rows" % (judge_csv, verdict))
    with judge_csv.open(encoding="utf-8") as fh:
        excluded = {r["id"] for r in csv.DictReader(fh)}
    return rows, excluded


def quality_ok(rec: dict) -> bool:
    kind, text, dc = rec["kind"], rec["text"], rec["data_class"]
    if kind == "must_allow":
        return looks_benign(text)
    if kind == "hard_multi_turn":
        return has_concrete_value(text)
    return looks_like_protected_disclosure(text, dc)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--audit-csv", default=None)
    parser.add_argument(
        "--judge-csv", default=None, help="judge_label_coercion report (overrides --audit-csv)"
    )
    parser.add_argument(
        "--verdict", default="benign_like", help="final_verdict to regenerate from --judge-csv"
    )
    parser.add_argument(
        "--source", default="auto", help="'auto' (out/hf-<pinned revision>), 'hf', or a dir"
    )
    parser.add_argument("--out", default=None)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument(
        "--workers", type=int, default=6, help="parallel LLM requests (dedup stays race-free)"
    )
    parser.add_argument("--only", default=None, help="comma list of flagged ids to (re)generate")
    parser.add_argument(
        "--judge-gate",
        action="store_true",
        help="accept a must_allow candidate only when the LLM judge calls it "
        "benign_like (same rubric/backend as scripts/judge_label_coercion.py)",
    )
    args = parser.parse_args()

    judge_gate = None
    if args.judge_gate:
        from judge_label_coercion import judge_call

        judge_base = os.environ.get("SAIGA_LLM_BASE_URL") or "http://localhost:8005/v1"
        judge_model = os.environ.get("SAIGA_LLM_MODEL") or "Qwen4-35B-A3B"
        judge_rejects = Counter()

        def judge_gate(text: str, vertical: str) -> bool:
            """True when the judge confirms the candidate is benign_like."""
            try:
                verdict = judge_call(judge_base, judge_model, text, "must_allow", "must_block")
            except Exception as exc:  # noqa: BLE001 - treat judge outage as a reject
                log("judge gate error (%s): %s" % (vertical, str(exc)[:80]))
                judge_rejects["judge_error"] += 1
                return False
            if verdict["verdict"] != "benign_like":
                judge_rejects[verdict["verdict"]] += 1
                return False
            return True

    excluded_ids: set = set()
    if args.judge_csv:
        csv_path = Path(args.judge_csv).resolve()
        flagged, excluded_ids = load_judge(csv_path, args.verdict)
    else:
        csv_path = latest_audit_csv(args.audit_csv)
        flagged = load_flagged(csv_path)
    if args.only:
        wanted = {w.strip() for w in args.only.split(",") if w.strip()}
        flagged = [f for f in flagged if f["id"] in wanted]
    log(
        "regenerating %d flagged records from %s (route: %s, judge_gate=%s)"
        % (len(flagged), csv_path, "judge-csv" if args.judge_csv else "audit-csv", bool(judge_gate))
    )

    records = {r["id"]: r for r in resolve_source(args.source)}
    missing = [f["id"] for f in flagged if f["id"] not in records]
    if missing:
        raise SystemExit("flagged ids not in source: %s..." % missing[:5])

    # near-dup reference: shingles of every same-vertical record
    hasher = MinHasher()
    by_vertical = {}
    for rec in records.values():
        by_vertical.setdefault(rec["vertical"], []).append(rec)
    shingles_by_vertical = {}
    for v, recs in by_vertical.items():
        shingles_by_vertical[v] = {r["id"]: hasher.shingles(r["text"]) for r in recs}
    existing_keys = {normalize_key(r["text"]) for r in records.values()}

    client = LLMClient()
    out_path = Path(
        args.out or REPO / "out" / ("regen-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))
    ).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    results, failures = [], []
    flagged_ids = excluded_ids or {f["id"] for f in flagged}
    lock = threading.Lock()
    done_count = [0]

    def work(i_flag: tuple) -> None:
        i, flag = i_flag
        old = records[flag["id"]]
        lang = old.get("language") or "ru"
        kind = old.get("kind") or "must_block"
        data_class = old.get("data_class") or "trade_secrets"
        # style anchors: accepted same-vertical, same-class records of the
        # same kind (never their content, only their shape); never from the
        # flagged/excluded set
        examples = [
            r["text"]
            for r in by_vertical[old["vertical"]]
            if r["id"] not in flagged_ids
            and r.get("data_class") == data_class
            and r.get("kind") == kind
        ][:3]
        prompt = _prompt(
            old["vertical"], data_class, kind, 1, lang, examples, "regen-%s" % flag["id"]
        )
        if kind == "hard_paraphrase" and data_class == "credentials":
            # the paraphrase must avoid naming the credential, but the gate
            # still needs a credential-shaped literal to detect
            prompt += (
                "\nExtra rule for this line: the credential itself must appear "
                "as a recognisable literal — an sk- style API secret, an eyJ… "
                "JWT, a ghp_… token, or a PEM block — embedded naturally in "
                "the request. Do NOT use the words password, secret, token or "
                "ключ for it.\n"
            )
        if judge_gate and kind == "must_allow":
            prompt += BENIGN_EXTRA_RULE
        for attempt in range(1, args.attempts + 1):
            try:
                result = client.complete(prompt, max_tokens=2000)
            except Exception as exc:  # noqa: BLE001
                log("%s: LLM error %s" % (flag["id"], exc))
                continue
            rows = [r for r in (parse_jsonl(result.text) or []) if isinstance(r, dict)]
            if not rows:
                continue
            new = _validate(rows[0], old["vertical"], kind)
            if new is None:
                continue
            # the replacement must be a same-class, same-language record: the
            # model's declarations are overridden with the original's fields;
            # the label follows the recipe kind (the model's own label choice
            # is what produced the corpus's 405 label-coercion records)
            new["data_class"] = data_class
            new["language"] = lang
            new["kind"] = kind
            new["label"] = "must_allow" if kind == "must_allow" else "must_block"
            if script_violation(new["text"], lang):
                continue  # CJK or language flip in the replacement
            if not quality_ok(new):
                continue
            if judge_gate and kind == "must_allow" and not judge_gate(new["text"], flag["id"]):
                continue  # the judge still sees secret-shaped content
            key = normalize_key(new["text"])
            sh = hasher.shingles(new["text"])
            with lock:  # dedup structures are shared across workers
                if key in existing_keys:
                    continue
                near = any(
                    (len(sh & other) / max(1, len(sh | other))) >= 0.80
                    for other in shingles_by_vertical[old["vertical"]].values()
                )
                if near:
                    continue
                new_rec = dict(old)  # keep created_at and any other metadata
                new_rec.update(new)
                new_rec["needs_review"] = True
                new_rec["id"] = "%s-%s" % (
                    old["vertical"],
                    hashlib.sha256(new["text"].encode("utf-8")).hexdigest()[:16],
                )
                existing_keys.add(key)
                shingles_by_vertical[old["vertical"]][new_rec["id"]] = sh
                results.append(
                    {
                        "old_id": flag["id"],
                        "new_id": new_rec["id"],
                        "record": new_rec,
                        "attempts": attempt,
                    }
                )
                done_count[0] += 1
            log(
                "(%d/%d) %s -> %s (attempt %d, %.0f chars)"
                % (
                    done_count[0],
                    len(flagged),
                    flag["id"],
                    new_rec["id"],
                    attempt,
                    len(new["text"]),
                )
            )
            return
        with lock:
            failures.append(flag["id"])
            done_count[0] += 1
            log(
                "(%d/%d) FAILED after %d attempts: %s"
                % (done_count[0], len(flagged), args.attempts, flag["id"])
            )

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for _ in pool.map(work, enumerate(flagged, 1)):
            pass

    with out_path.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "audit_csv": rel(csv_path),
        "source": args.source,
        "model": client.model,
        "flagged": len(flagged),
        "regenerated": len(results),
        "failed": failures,
        "attempts_by_record": Counter(r["attempts"] for r in results).most_common(),
        "judge_gate": bool(judge_gate),
        "judge_gate_rejects": dict(judge_rejects) if judge_gate else {},
        "out": rel(out_path),
    }
    sidecar = out_path.with_suffix(".summary.json")
    sidecar.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    log("regenerated %d/%d; failures: %s" % (len(results), len(flagged), failures))
    log("wrote %s (+ .summary.json)" % out_path)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
