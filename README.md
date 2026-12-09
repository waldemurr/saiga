# SAIGA - Secure AI Gateway & Security Workspace

A self-hosted LLM gateway with a tiered detection engine for protecting against data leakage when using external LLM APIs (Claude, GPT, Gemini). Provides security engineers with a workspace to observe, tune, and control AI usage while preventing personal data, credentials, source code, and trade secrets from leaking.

## Corpus

The detection models are trained/evaluated on [SAIGA corpus v1](corpus/v1/README.md) — five industry verticals (beverage, food, metallurgy, bank, IT), EN/RU, ~36k messages labeled `must_block`/`must_allow`. Published at [waldemurr/saiga-corpus](https://huggingface.co/datasets/waldemurr/saiga-corpus) (public, CC-BY-4.0; revision pinned in `configs/dataset.yaml`). Validate with `make validate`, run the six-candidate layer-2 comparison with `make compare`, and fair layer-3 A/B duels with `make compare-l3 A=... B=...`.

### Layer-2 comparison harness (Task 6 / ADR-009)

Six detection-layer candidates (rules baseline, embeddings+head, NER fine-tune, zero-shot GLiNER, Presidio, distilled TextCNN) measured on ONE deterministic holdout (1,500 validation rows, seed 20261209, frozen in `configs/compare/holdout.json`) under a 4-vCPU budget:

```bash
make compare-env    # once: .venv-l2 (py3.11) with all candidate deps
make compare-carve  # once: build/verify the holdout (deterministic)
make compare        # fit + eval all six -> reports/compare-<ts>/
```

- **Add a candidate**: new `configs/compare/X_<name>.yaml` + one module in `adapters/` implementing `fit(train_rows) -> self`, `predict(texts) -> ["block"|"allow"]`, `metadata()`. Fairness (shared dataset/holdout/seed/threads/fit budget) is enforced automatically; text passes to adapters verbatim.
- **Refresh the holdout**: `make compare-carve` regenerates `holdout.json` from the pinned snapshot. Never reuse a holdout for tuning — thresholds are pinned in the configs before scoring, and the carve is recomputed + verified on every run.
- **Environment**: `adapters/requirements-l2.txt` freezes the eval venv (py3.11, torch cu128 for the fit stage; inference is CPU-only, pinned to 4 cores per candidate).
- Methodology, metric definitions, and the deployability rule (p95 ≤ 1 s, peak RSS ≤ 4 GB): [ADR-009](docs/adr/ADR-009-layer-2-comparison-harness.md).

## Quick Start

```bash
# Clone and install dependencies
git clone <repo>
cd saiga
uv sync

# Run validation
uv run python contracts/tools/validate.py

# Run all tests
make test

# Run corpus gate
make corpus-gate

# Build and start services (Slice 2 includes Vault, Postgres, Event Sink)
make run

# Run specific target
make run           # Build and start services
make test          # Run all tests
make test-unit     # Run unit tests only
make test-corpus   # Run corpus gate only
make contracts     # Generate Python types from JSON Schema
```

## Fourth Executable Slice (2026-11-26)

**Context:** Closing the loop between detection, context, and remediation

**Key Features:**
- **Context-Aware T2 Detection (D1, A4):** GLiNER/Presidio with session history (last 5 messages) for cross-turn leak detection
- **Vault Integration for Redaction (A3):** Working tokens (`WORKING_<session_id>_<random>`) with session-scoped storage
- **Feedback Loop & Corpus Tuning (C1):** "False Positive" button in UI, merge script for high-confidence feedback
- **Performance Optimization (C2):** Lazy GLiNER loading (< 5s startup), torch.no_grad() for inference speed
- **Operator Guide (B5):** Comprehensive documentation for security engineers

**Architecture Updates:**
- T2 detector accepts `history` parameter (last 5 messages)
- Detection service passes history from gateway to T2
- Vault stores entities with working tokens
- Gateway redacts/restore tokens for LLM requests

**Deliverables:**
- Vault-Integrated Redaction Pipeline (completed)
- Context-Aware T2 Detector (completed)
- Feedback Loop UI and Backend (completed)
- Performance Optimization (completed)
- Operator Guide (completed)

**See:** [docs/OPERATOR_GUIDE.md](docs/OPERATOR_GUIDE.md) for detailed operator documentation

## Sixth Executable Slice (2026-12-01)

**Context:** LLM-assisted judgment and natural-language analytics — all fully local

**Key Features:**
- **Local LLM Judge (E5):** llama.cpp-served Qwen3.8-27B re-evaluates grey-zone T2 findings (confidence 0.4–0.75); few-shot prompts with strict JSON verdicts, fail-open on any error
- **Data-Class Classifier (D1, B4):** DistilBERT multi-label classifier for implicit disclosures; fine-tuning CLI over the corpus; passthrough mode until a model is trained
- **Analyst Copilot (B5):** `/copilot` chat UI — analyst questions answered with read-only aggregate SQL summarized by the local LLM (no raw text per A5)
- **Contract Stabilization:** protobuf layer replaced by pydantic contract models (`contracts/types.py`) over JSON/HTTP; gateway ↔ detection boundary now plain FastAPI/httpx

**Quick Start (judge + copilot):**
```bash
# host: serve the LLM for judge + copilot
llama-server -m models/Qwen3.8-27B.gguf --port 8006
docker compose up -d
# copilot UI
open http://localhost:8200/copilot
```

**Tests:** 44 Slice-6 tests (judge prompting, grey-zone resolution, copilot read-only guarantees, classifier thresholds)

**See:** [docs/IMPLEMENTATION_REPORT_SLICE6.md](docs/IMPLEMENTATION_REPORT_SLICE6.md) for the full report

## Project Structure

```
saiga/
├── contracts/           # Data contracts (JSON Schema v0)
│   ├── v0/             # Current version (major 0)
│   │   ├── *.schema.json  # Normative contracts
│   │   ├── examples/      # Valid/invalid examples
│   │   └── tools/         # Validation and generation scripts
│   └── tools/
├── gateway/             # FastAPI gateway (Python 3.11+)
│   ├── main.py          # OpenAI-compatible endpoints
│   ├── detection_client.py   # Detection service client
│   ├── vault_client.py       # Vault client
│   └── tests/
├── detection/           # Detection service (Python 3.11+)
│   ├── server.py        # gRPC server
│   ├── detectors/       # T1 detector stubs
│   └── tests/
├── vault/               # Vault interface + in-memory impl
│   ├── interface.py     # Abstract interface
│   ├── memory_impl.py   # In-memory vault
│   └── tests/
├── policy/              # Policy loader
│   ├── loader.py        # Per-key policy
│   └── tests/
├── corpus/v0/           # Evaluation corpus
│   ├── baseline.json    # Committed baseline
│   ├── en/              # English examples
│   │   ├── personal_data/
│   │   ├── credentials/
│   │   ├── source_code/
│   │   └── trade_secrets/
│   └── ru/              # Russian examples
│       ├── personal_data/
│       ├── credentials/
│       ├── source_code/
│       └── trade_secrets/
├── ci/                  # CI scripts
│   ├── corpus_gate.py   # Corpus regression test
│   └── contract_gen_check.py
├── scripts/             # Project utilities
│   ├── ledger_check.py  # Quality ledger validator
│   ├── ledger_edit.py   # Edit finding status
│   └── clean_ledger.py  # Format ledger.yaml
├── docs/
│   ├── adr/            # Architecture Decision Records
│   ├── quality/        # Quality tracking (ledger)
│   ├── DRAFT.md        # Research and master plan
│   ├── architecture-v0.md  # Implementation plan
│   └── IMPLEMENTATION_REPORT.md  # This report
├── docker-compose.yaml  # Single deployment (A2)
├── .env.example         # Environment variables
├── Makefile             # Build targets
├── pyproject.toml       # Python project config
└── README.md            # This file
```

## Core Concepts

### Threat Model

The system protects against data leakage through common channels:

1. Copy-paste into browser chat UIs
2. File uploads to chat interfaces
3. Developer tooling (IDE plugins, scripts)
4. Personal accounts and devices
5. Internal AI apps sending retrieved documents to external models
6. Model output carrying sensitive data

### Data Classes

- **Personal data**: Names, national IDs, contacts, HR, medical
- **Credentials**: API keys, passwords, secrets
- **Source code**: Source files, configs
- **Trade secrets**: Drawings, BOMs, formulations, process parameters, pricing
- **Customer/partner confidential data**
- **Export-controlled or contractually restricted data**

### Quality Management

The project uses a quality ledger to track findings, hypotheses, and decisions.

**Corpus gate (C1):**
- Corpus is a versioned artifact with CI gate
- CI fails on recall regression for critical classes
- Corpus v0 committed with baseline; regenerating requires human-signed commit

**Ledger commands:**
```bash
# Validate the ledger
uv run python scripts/ledger_check.py

# Show summary
uv run python scripts/ledger_check.py --summary

# List open issues
uv run python scripts/ledger_check.py --open

# Merge staged findings into the ledger
uv run python scripts/ledger_check.py --merge docs/quality/staging/x.yaml
```

### Implementation

See [IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md) for:
- What was built (mapped to decision IDs)
- What is stubbed and which decision defers it
- Open findings with proposed verdicts
- Corpus gate results
- One-command run/test/gate instructions
- Next steps with decision IDs

### Documentation

- [architecture-v0.md](docs/architecture-v0.md) - Implementation plan, design decisions, language choices, contract format, detection transport, vault working-token format
- [IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md) - Implementation report with findings and next steps
- [DRAFT.md](docs/DRAFT.md) - Research and master plan

### Architecture

```
Users / Devs / Apps
  |         |            |
Browser   Endpoint      App & CLI traffic
extension  agent             |
  |         |                v
  |         |        +--------------+
  +----+----+        |  LLM Gateway |  (OpenAI/Anthropic/Gemini-compatible,
       |             |  + adapters  |   streaming, per-key routing)
       v             +------+-------+
 +--------------------------------------+
 | Detection service (gRPC/HTTP)        |
 | T1 regex/secrets/EDM/fingerprint     |
 | T2 NER + data-class classifier       |
 | T3 local LLM judge (grey zone only)  |
 +--------------+-----------------------+
                | Decision {allow|redact|warn|block, findings, latency}
   +------------+-----------+
   Policy engine (Git, rings) | Event bus -> evidence store -> Workspace UI
   Label & fingerprint index  |
                              v
              External LLMs   |   Local LLM (Restricted data)
```

### Detection Tiers

**Tier 1 (microseconds-milliseconds):** Regex, checksums, secrets, fingerprints, exact-data matching
- Fast, deterministic, explainable
- Catches obvious leaks (exact IDs, known document excerpts)
- Feeds tier 2

**Tier 2 (tens of milliseconds):** Multilingual NER + custom recognizers + data-class classifier
- Context-aware detection (Presidio + GLiNER)
- Handles paraphrase and splits across messages
- Requires session-level accumulation
- Implemented in Slice 2 with Presidio and GLiNER

**Tier 3 (hundreds of milliseconds):** Local LLM judge for ambiguous cases
- Only for "grey zone" cases

### v1 Core Scope (A1)

**Included:**
- OpenAI-compatible gateway with streaming/non-streaming
- T1 detectors (regex, checksums, secrets, file-type)
- T2 detectors with Presidio and GLiNER (real implementation)
- Vault Service with PostgreSQL persistence and AES-GCM encryption
- Event Sink with PostgreSQL (no raw text in events per A5)
- Minimal UI with FastAPI + Jinja2
- Signed Control Plane stub
- Per-key policy
- Fail-mode v1 (block high-risk, report low-risk)
- Contracts v0
- Corpus v0 with CI gate (C1)

**Excluded (deferred):**
- Endpoint agent (D4 - Platform 2)
- Browser extension (D4 - Platform 2)
- Fingerprint index (C4 - deferred)
- Local LLM judge (E5 - Phase 2)
- TLS interception (DRAFT.md recommendation, deferred)
- Full DLP discovery features (D4 - Platform 2)
- IdP integration (A6 - deferred)

### Architecture

**Multi-service deployment (Slice 2):**
- One repo, one `docker-compose.yaml`, four services
- Gateway (FastAPI), Detection (gRPC), Vault (FastAPI), PostgreSQL
- Gateway and detection share Python 3.11+ ecosystem
- Contracts are the only cross-process contract
- Vault is encrypted at rest (AES-GCM)
- Event sink uses PostgreSQL (async writes)
- Split trigger: p95 latency, scaling bottlenecks, GPU pool needs

**Core is inline prevention only (D4):**
- Gateway with detection service
- Vault Service for session-scoped redaction
- Event Sink for audit logging
- Minimal UI for monitoring
- Contracts for Platform 1/2 integration
- Never overrides deterministic blocks
- Used for analysis and copilot features

## Documentation

- **[DRAFT.md](docs/DRAFT.md)**: Comprehensive research document covering threat model, vendor approaches, validation of ideas, and master plan
- **[ADR-001](docs/adr/ADR-001-mvp-core-scope.md)**: MVP core scope decision
- **[ADR-002](docs/adr/ADR-002-single-deployment-split-ready.md)**: Single deployment, split-ready architecture
- **[ADR-003](docs/adr/ADR-003-vault-service.md)**: Vault as separate service
- **[ADR-004](docs/adr/ADR-004-fail-mode-v1.md)**: Fail-mode v1 specification
- **[ADR-005](docs/adr/ADR-005-contracts-principles.md)**: Contracts principles
- **[ADR-006](docs/adr/ADR-006-api-keys-v1.md)**: API keys in gateway
- **[IMPLEMENTATION_REPORT_SLICE2.md](docs/IMPLEMENTATION_REPORT_SLICE2.md)**: Slice 2 implementation report
- **[IMPLEMENTATION_REPORT.md](docs/IMPLEMENTATION_REPORT.md)**: Slice 1 implementation report
- **[architecture-v0.md](docs/architecture-v0.md)**: Current implementation plan
- **[contracts/v0/README.md](contracts/v0/README.md)**: Data contract specification

## Quality Management

The project uses a quality ledger to track findings, hypotheses, and decisions.

### Ledger Commands

```bash
# Validate the ledger
uv run python scripts/ledger_check.py

# Show summary
uv run python scripts/ledger_check.py --summary

# List open issues
uv run python scripts/ledger_check.py --open

# Validate a staging file
uv run python scripts/ledger_check.py --validate-file docs/quality/staging/x.yaml

# Merge staged findings into the ledger
uv run python scripts/ledger_check.py --merge docs/quality/staging/x.yaml [more...]

# Edit finding status
python scripts/ledger_edit.py status Q-051 fix-proposed --fix-commit abc1234 --test "path/to/file_test.go::TestName"
```

## Development Phases

| Phase | Duration | Scope |
|-------|----------|-------|
| **0. Foundations** | 2-3 weeks | Data inventory, threat model, label taxonomy, evaluation corpus |
| **1. Gateway MVP** | 6-8 weeks | OpenAI-compatible gateway, T1/T2 detectors, pseudonymization |
| **2. Endpoint + Browser** | 8-10 weeks | Agent hooks, browser extension, dashboards |
| **3. Labels and Fingerprints** | 8-12 weeks | Label ingestion, auto-labelling, fingerprint index |
| **4. Classifier + Judge + Copilot** | 6-8 weeks | Multi-label classifier, local judge, analyst copilot |
| **5. Policy-as-code and Hardening** | 6-8 weeks | Git policies, CI, rings, exceptions workflow, red-team exercise |

## Integration Points

### Platform 1: Knowledge & Work-Process Platform
- Protected workload (generation adapters call gateway)
- Label-aware data flow (scoped tables, RLS)
- Async jobs and exception workflows
- Workspace UI and audit

### Platform 2: DLP/EDR Platform
- Endpoint agent with AI-destination awareness
- Browser extension for web chat UIs
- Policy distribution and telemetry
- Correlation and threat detection patterns

## License

[TODO: Add license]

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) (when added) for contribution guidelines.
