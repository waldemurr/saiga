# SAIGA - Secure AI Gateway & Security Workspace

A self-hosted LLM gateway with a tiered detection engine for protecting against data leakage when using external LLM APIs (Claude, GPT, Gemini). Provides security engineers with a workspace to observe, tune, and control AI usage while preventing personal data, credentials, source code, and trade secrets from leaking.

## Quick Start

```bash
# Clone and install dependencies
git clone <repo>
cd saiga
uv sync

# Run validation
uv run python contracts/tools/validate.py
```

## Project Structure

```
saiga/
├── contracts/           # Data contracts (JSON Schema v0)
│   ├── v0/             # Current version (major 0)
│   │   ├── *.schema.json  # Normative contracts
│   │   ├── FIELDS.md      # Generated field documentation
│   │   ├── examples/      # Valid/invalid examples
│   │   └── tools/         # Validation and generation scripts
│   └── tools/
├── docs/
│   ├── adr/            # Architecture Decision Records
│   ├── quality/        # Quality tracking (ledger)
│   └── DRAFT.md        # Research and master plan
├── scripts/            # Project-specific utilities
│   ├── ledger_check.py # Validate and manage quality ledger
│   ├── ledger_edit.py  # Edit finding status
│   └── clean_ledger.py # Format ledger.yaml
└── [future: agents/, core/, platform1/, platform2/]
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
- Context-aware detection
- Handles paraphrase and splits across messages
- Requires session-level accumulation

**Tier 3 (hundreds of milliseconds):** Local LLM judge for ambiguous cases
- Only for "grey zone" cases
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
