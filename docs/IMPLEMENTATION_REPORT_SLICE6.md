# SAIGA Sixth Executable Slice — Implementation Report

**Date:** 2026-12-01
**Status:** Complete
**Scope:** Local LLM Judge (E5), Data-Class Classifier (D1/B4), Analyst Copilot (B5), Contract/Transport Stabilization

---

## Executive Summary

The Sixth Executable Slice adds **LLM-assisted judgment for grey-zone detections** and **natural-language analytics**. All three new capabilities run on a **fully local** stack (llama.cpp serving Qwen3.8-27B), so no sensitive data leaves the deployment:

1. **Local LLM Judge (E5):** A judge service that re-evaluates findings whose confidence falls into the grey zone (0.4 ≤ c < 0.75), confirming or rejecting them with a strict JSON verdict (~0.8–1.1 s per call).
2. **Data-Class Classifier (D1, B4):** A DistilBERT multi-label classifier that covers implicit disclosures regex/NER miss, with a fine-tuning pipeline over the corpus.
3. **Analyst Copilot (B5):** A `/copilot` chat UI that answers analyst questions with read-only SQL aggregates summarized by the local LLM (no raw text, per A5).

As part of this slice the gateway ↔ detection boundary was stabilized: the missing protobuf layer was replaced by **pydantic contract models** (`contracts/types.py`) over **JSON/HTTP transport** (FastAPI + httpx), removing the gRPC/protobuf build dependency.

---

## What Was Built

### 1. Local LLM Judge (E5)

#### Implementation
- **`judge/service.py`** — FastAPI service (port 8007) in front of a llama.cpp-compatible endpoint (`JUDGE_LLM_URL`, default `host.docker.internal:8006`, model Qwen3.8-27B, `temperature=0.1` for deterministic verdicts).
- **`judge/prompt_engineer.py`** — builds few-shot prompts (benign / clear-secret / grey-zone codename examples) and parses strict JSON verdicts with safe degradation on any parse failure.
- **`gateway/judge_client.py`** — gateway-side client; every failure is fail-open (A4).

#### Grey-Zone Hook (gateway/main.py)
After T2, findings with confidence in `[JUDGE_GREY_ZONE_LOW, JUDGE_GREY_ZONE_HIGH)` (default 0.4–0.75) are re-judged:
- confirmed → confidence/class refined, `validated=true`, judge reasoning stored in `ext`
- rejected → benign-ized and dropped from the decision

#### Measured Behavior (Qwen3.8-27B)
| Input | Verdict | Latency |
|---|---|---|
| `sk-live-9f2ac4d7...` (clear credential) | sensitive / credentials / 0.9 | 1.15 s |
| Public bubble-sort gist (flagged source_code) | **not sensitive / benign / 0.95** | 0.94 s |
| "Project Nightingale demo slipped" (grey zone) | sensitive / trade_secrets / 0.6 | 0.87 s |

### 2. Data-Class Classifier (D1, B4)

- **`detection/detectors/t2_classifier.py`** — DistilBERT multi-label classifier over the five SAIGA data classes. Lazy-loaded (C2); if no fine-tuned model exists on disk it runs in **passthrough mode** (no findings, no errors), consistent with fail-mode A4.
- **`corpus/fine_tune_classifier.py`** — fine-tuning CLI (`--corpus`, `--out`, `--epochs`); trains on `corpus/v0/*.jsonl` records of the form `{"text", "labels"}`, multi-label sigmoid loss, held-out exact-match report.
- Wired into the detection server's T2 path alongside the NER detector.

### 3. Analyst Copilot (B5)

- **`gateway/routes_copilot.py`** — `/copilot` (UI) and `/copilot/api/ask`:
  - Rule-based intent routing to a **fixed set of read-only aggregate queries** (no free-form SQL: no INSERT/UPDATE/DELETE/DDL, no raw-text columns — A5).
  - Local LLM summarizes the rows (2–4 sentences, aggregates only).
- **`gateway/templates/copilot.html`** — chat UI with suggestion chips, raw-row table, per-answer query/latency metadata.
- `EVENTS_DB_URL` plumbing: the aggregator now derives its sync (psycopg2) URL from `DATABASE_URL` when `EVENTS_DB_URL` is not set.

### 4. Contract / Transport Stabilization

- **`contracts/types.py`** — pydantic models (`Finding`, `DetectRequest/Response`, `TextPart`, `DetectorStatus`, `Event`) mirroring `contracts/v0/*.schema.json`.
- **`detection/server.py`** — converted from (never-generated) gRPC to **FastAPI HTTP** (`/detect`, `/health`) on the same port; detector-local finding dataclasses are normalized into contract `Finding`s with span offsets in `evidence_ref`.
- **`gateway/detection_client.py`** — httpx client over the same contract.
- Docker healthchecks switched from curl/gRPC to stdlib `urllib` (images are curl-less).

---

## Infrastructure Fixes (prerequisite work in this slice)

The stack had multiple startup blockers, all fixed and verified healthy:

| Issue | Fix |
|---|---|
| `sqlalchemy[asyncio]` missing greenlet | dependency extra added |
| `vault/postgres_impl.py` missing `Base`/column imports + async session factory misuse | imports fixed; `_get_session` made sync factory |
| `vault/service.py` `add_event_handler` removed in new FastAPI | lifespan context swap |
| `db/models.py` missing `VaultEntry` | model added (single source of truth; duplicate removed) |
| Vault fell back to `postgres:postgres` DSN | `DATABASE_URL` passed to vault service |
| Gateway flat imports (`from vault_client import ...`) | package-qualified imports; `policy`/`upstream`/`gateway` `__init__.py` |
| `Event`/`datetime` missing in gateway | contract model added; imports fixed |
| Event-ID collision (`evt_{counter:26}` padding) | UUID-based `event_id` |
| Decision FK violation | decision now links to the exact persisted event |
| `t2_ner.py` `from typing import list` | corrected typing imports |
| T1 secrets detector missed `sk-live-`/`password:` | credentials pattern set added |
| Copilot aggregator wrong DB/dialect | `EVENTS_DB_URL` + `postgresql+psycopg2://` derivation; `psycopg2-binary` dependency |

**Final state:** all five services (`postgres`, `vault`, `detection`, `judge`, `gateway`) healthy; end-to-end verified:
- Credentials message → **blocked** (`403 Blocked by fail-mode`, ~2.1 s)
- Benign message → **allowed** (`200`, ~2.0 s incl. upstream attempt)
- Copilot answers from live data (e.g. `credentials: cnt=2, avg_confidence=0.8`) with LLM summary in ~0.9 s

---

## Tests

**44 tests, all passing** (`uv run python -m pytest judge/tests gateway/tests/test_grey_zone_judge.py gateway/tests/test_copilot.py detection/tests/test_t2_classifier.py`):

- `judge/tests/test_prompt_engineer.py` (14): prompt construction, JSON parsing incl. fences/prose/invalid classes/confidence clamping/safe defaults
- `gateway/tests/test_grey_zone_judge.py` (9): grey-zone boundaries (0.4 inclusive, 0.75 exclusive), confirm/reject/fail-open, mixed findings
- `gateway/tests/test_copilot.py` (14): intent routing, read-only SQL guarantee (word-boundary keyword check), A5 raw-text exclusion
- `detection/tests/test_t2_classifier.py` (7): passthrough mode, confirm threshold, multi-label, singleton

---

## Latency Measurements (warm)

| Path | Latency |
|---|---|
| Detection `/detect` (T1+T2) | ~0.95 s |
| Judge verdict | 0.79–1.14 s |
| Copilot answer (query + LLM summary) | ~0.9 s |
| Gateway full path | ~2.0–3.3 s |

**Known issue (open finding):** T1 detection at ~0.95 s exceeds the 50 ms (1 KB) latency budget (C2). The gateway fail-opens on timeout and the request proceeds, so availability is preserved, but T1 budget compliance requires detector optimization (lazy GLiNER load dominates; first call is ~23 s warmup). Recommend tracking as a dedicated quality finding.

---

## Configuration

New environment variables (all optional, sensible defaults):

| Variable | Default | Purpose |
|---|---|---|
| `JUDGE_LLM_URL` | `http://host.docker.internal:8006` | llama.cpp endpoint |
| `JUDGE_LLM_MODEL` | `Qwen3.8-27B` | model name at the endpoint |
| `JUDGE_TIMEOUT_S` | `8` | judge LLM call timeout |
| `JUDGE_GREY_ZONE_LOW` / `JUDGE_GREY_ZONE_HIGH` | `0.4` / `0.75` | grey-zone confidence window |
| `T2_CLASSIFIER_MODEL_PATH` | `corpus/models/t2_classifier` | fine-tuned classifier dir |
| `T2_CLASSIFIER_THRESHOLD` | `0.55` | classifier confirm threshold |
| `EVENTS_DB_URL` | derived from `DATABASE_URL` | copilot/analytics DB |

---

## ADR/Contract Notes

- gRPC removal does not violate A5/ADR-005: the JSON schema contracts remain the source of truth; `contracts/types.py` mirrors them and the HTTP transport carries the same payloads. If the A2 split trigger fires, the transport can be swapped without contract changes.
- The judge never makes the final decision: it only refines confidence/class of existing T2 findings. Fail-mode (ADR-004) continues to govern actions.
