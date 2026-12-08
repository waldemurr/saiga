# SAIGA Agents

This document describes the autonomous agents that work on the SAIGA project, their responsibilities, and how they interact with the quality ledger.

## Agent Types

### Quality Agent

**Role:** System-wide quality gatekeeper

**Responsibilities:**
- Validates all changes against the quality ledger
- Ensures findings have proper evidence, status transitions, and tracking
- Maintains the integrity of `docs/quality/ledger.yaml`
- Generates staging files for new findings and hypotheses

**Key Scripts:**
- `scripts/fetch_hf.py` - Fetch the pinned corpus revision from HF (`make fetch [REV=...]`; writes `out/hf-<revision>/.revision`)
- `scripts/audit.py` - Corpus audit (script_mix, label coercion, straddles, manual sample)
- `scripts/ledger_check.py` - Validation, query, merge
- `scripts/ledger_edit.py` - Edit finding status
- `scripts/clean_ledger.py` - Format ledger.yaml

**Ordering:** every corpus audit/validation run starts with `make fetch`, so the
tools operate on the exact published bytes (the HF repo is the corpus source of
truth; the local `out/` snapshot is gitignored and pinned via
`configs/dataset.yaml`).

**Ledger Structure:**

```yaml
# docs/quality/ledger.yaml
findings:
  - id: Q-001
    module: contracts/v0/detect.schema.json
    severity: high
    kind: security
    title: "DetectRequest must enforce max_text_length"
    evidence: "Users can send unbounded text, causing DoS"
    status: open
    found_by: "quality-agent"
    found_at: "2026-11-26"

hypotheses:
  - module: detection-engine
    question: "Does session-level accumulation miss cross-turn leaks?"
    found_by: "quality-agent"
    found_at: "2026-11-26"
```

**Entry Schema (findings):**
- `id` - Q-NNN (new) or F-NN (carried over)
- `module` - File or package path
- `severity` - critical | high | medium | low
- `kind` - bug | security | contract | dead-code | perf | docs | test | tooling | decision
- `title` - One line
- `evidence` - Reproduction path or command
- `status` - open | fix-proposed | verified | rejected | wontfix | closed-prior
- `found_by`, `found_at`, `fix_commit`, `test`, `verified_by`, `decision`

**Entry Schema (hypotheses):**
- `module` - Path
- `question` - Belief to verify
- `found_by` - Agent name
- `found_at` - Date

**Validation Rules:**
- Findings need a reproduction (`evidence` cannot be empty)
- `verified` needs a test and a verifier
- `wontfix` needs a human decision
- IDs are unique and follow pattern

**Workflow:**
1. Auditor writes to `docs/quality/staging/x.yaml` (ids start with Q-?)
2. Quality agent validates staging file
3. Merge into main ledger via `ledger_check.py --merge`
4. Assigns Q-NNN IDs, deletes staging file

### Architecture Decision Record Agent

**Role:** Maintains ADRs and ensures they follow the format

**Responsibilities:**
- Creates new ADRs following the template
- Ensures ADRs have context, decision, alternatives, consequences, revisit criteria
- Links ADRs to contracts and research docs
- Updates ADR index in `docs/adr/README.md`

**ADR Template:**
```markdown
# ADR-XXX-{slug}

## Status
[accepted | rejected | proposed | superseded | deprecated]

## Context
[What need are we addressing? What are the key facts?]

## Decision
[What have we decided? What are the concrete changes?]

## Alternatives
[What other options did we consider? Why were they rejected?]

## Consequences
[Positive outcomes, negative outcomes, migration path]

## Revisit when
[Conditions that trigger a review]
```

**Related Files:**
- `docs/adr/ADR-001-mvp-core-scope.md`
- `docs/adr/ADR-002-single-deployment-split-ready.md`
- `docs/adr/ADR-003-vault-service.md`
- `docs/adr/ADR-004-fail-mode-v1.md`
- `docs/adr/ADR-005-contracts-principles.md`
- `docs/adr/ADR-006-api-keys-v1.md`

## Agent Coordination

### Finding Workflow

```
Auditor
  └─> writes staging file (Q-?)
       └─> quality-agent validates
            └─> merge into ledger
                 └─> assign Q-NNN
                      └─> delete staging file
```

### Decision Workflow

```
Agent
  └─> proposes ADR
       └─> review by stakeholders
            └─> update status
                 └─> update ADR index
```

## Running Agents

### Manual Agent Execution

```bash
# Quality agent - fetch the pinned corpus revision (before audit/validate)
make fetch               # or: make fetch REV=v1.0.1

# Quality agent - audit the fetched snapshot
make audit

# Quality agent - validate ledger
uv run python scripts/ledger_check.py

# Quality agent - list open issues
uv run python scripts/ledger_check.py --open --min-severity medium

# Quality agent - show specific finding
uv run python scripts/ledger_check.py --show Q-051

# Clean ledger format
python scripts/clean_ledger.py docs/quality/ledger.yaml docs/quality/ledger.yaml.clean

# Edit finding status
python scripts/ledger_edit.py status Q-051 fix-proposed --fix-commit abc1234 --test "contracts/v0/detect.schema.json::DetectRequest"
```

### Automated Agent Checks (CI)

```yaml
# .github/workflows/quality.yml
- name: Validate ledger
  run: uv run python scripts/ledger_check.py

- name: Validate contracts
  run: uv run python contracts/tools/validate.py

- name: Validate published corpus (fetch pinned revision first)
  run: |
    pip install numpy pyarrow huggingface_hub pyyaml
    python scripts/validate.py --from-hf "$(python -c 'import yaml;print(yaml.safe_load(open("configs/dataset.yaml"))["repo"])')" \
      --revision "$(python -c 'import yaml;print(yaml.safe_load(open("configs/dataset.yaml"))["revision"])')" \
      schema balance dedup leakage script_mix label_coercion
```

## Agent Configuration

### Quality Agent Settings

Located in `docs/quality/ledger.yaml`:

```yaml
# Severity thresholds (low, medium, high, critical)
min_severity: low

# Auto-assign modules based on file path
module_patterns:
  contracts: "contracts/v0"
  core: "core"
  scripts: "scripts"
```

### ADR Agent Settings

Located in `docs/adr/README.md`:

```markdown
| ADR | Decision | Status | Review by | Trigger-based revisit |
|---|---|---|---|---|
| [001](ADR-001-mvp-core-scope.md) | ... | Accepted | 2027-02-26 | Pilot gate |
```

## Agent Failures and Escalation

If an agent cannot proceed:

1. **Quality agent validation fails**:
   - Check staging file format
   - Verify all required fields are present
   - Ensure IDs follow pattern (Q-? for staging, Q-NNN/F-NN for ledger)

2. **ADR template violation**:
   - Ensure all sections (Context, Decision, Alternatives, Consequences, Revisit) are present
   - Status must be one of: accepted, rejected, proposed, superseded, deprecated

3. **Ledger merge conflicts**:
   - Ensure no duplicate (module, title) pairs
   - IDs must be unique

## Future Agent Types

- **Contract Validator Agent**: Validates JSON Schema contracts against examples
- **Test Generation Agent**: Generates tests for findings and hypotheses
- **Documentation Generator Agent**: Auto-generates docs from contracts and ADRs
- **Performance Benchmark Agent**: Runs benchmarks on detection tiers

## Contact

For questions about agents, see:
- [Quality Ledger Process](docs/process.md) (when added)
- [DRAFT.md](docs/DRAFT.md) - Section on quality management
- [scripts/ledger_check.py](scripts/ledger_check.py) - Agent implementation
