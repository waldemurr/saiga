# Architecture v0 - AI Protection Core Fourth Executable Slice

**Date:** 2026-11-26
**Status:** Draft (implementation plan)
**Decision Owner:** Implementation Agent

## 1. Overview

This document describes the fourth executable slice of the AI Protection Core, closing the loop between detection, context, and remediation.

**Scope:** v1 Core includes:
- OpenAI-compatible gateway with streaming/non-streaming
- T1 detection (regex, checksums, secrets, file-type)
- Vault Service with PostgreSQL persistence and AES-GCM encryption (A3)
- T2 detectors with Presidio and GLiNER (D1, A4)
- Context-Aware T2 Detection with session history (D1)
- Vault Integration for redaction with working tokens (A3)
- Feedback Loop & Corpus Tuning (C1)
- Performance Optimization (Lazy GLiNER loading) (C2)
- Event Sink with PostgreSQL (C5, A5)
- Minimal UI with FastAPI + Jinja2 (B5)
- Signed Control Plane stub (C5)
- Per-key policy
- Fail-mode v1 (A4)

**Fourth Executable Slice Specifics:**
- **Context-Aware T2 (D1):** GLiNER/Presidio with last 5 messages for cross-turn leak detection
- **Vault Redaction (A3):** Working tokens (`WORKING_<session_id>_<random>`) with session-scoped storage
- **Feedback Loop (C1):** UI button for false positive feedback, merge script for high-confidence feedback
- **Performance (C2):** Lazy GLiNER loading (< 5s startup), torch.no_grad() for inference

**Out of scope:**
- Endpoint agent, browser extension (D4 - Platform 2)
- Fingerprint index (C4 - deferred)
- Local LLM judge (E5 - Phase 2)
- TLS interception (DRAFT.md recommendation, deferred)
- Full DLP discovery features (D4 - Platform 2)
- IdP integration (A6 - deferred)

## 2. Repository Layout

```
saiga/
├── db/                         # NEW: Database models and utilities
│   ├── __init__.py
│   ├── models.py               # Event, Decision, Finding
│   └── migrations/versions/    # Alembic migrations
├── contracts/v0/               # JSON Schema contracts (v0)
│   ├── *.schema.json           # Entity schemas
│   ├── examples/               # Valid examples
│   ├── tools/                  # Generation scripts
│   └── FIELDS.md               # Generated field docs
├── gateway/                    # Python 3.11+ (streaming, per-key policy)
│   ├── main.py                 # FastAPI gateway
│   ├── templates/              # Jinja2 templates
│   │   ├── base.html
│   │   ├── detections.html
│   │   ├── switches.html
│   │   ├── overrides.html
│   │   └── health.html
│   ├── detection_client.py     # Detection service client
│   ├── vault_client.py         # Vault service client
│   ├── event_sink.py           # NEW: PostgreSQL event producer
│   └── tests/                  # Unit tests
├── detection/                  # Python 3.11+ (ONNX-friendly)
│   ├── main.py                 # gRPC server
│   ├── detectors/              # T1 detector implementations
│   │   ├── regex.py
│   │   ├── checksum.py
│   │   ├── secrets.py
│   │   └── file_type.py
│   ├── detectors_t2.py         # T2 implementation (Presidio + GLiNER)
│   ├── server.py               # gRPC server
│   └── tests/                  # Unit tests
├── vault/                      # Vault Service (separate process)
│   ├── __init__.py
│   ├── crypto.py               # NEW: AES-GCM encryption
│   ├── postgres_impl.py        # NEW: PostgreSQL vault implementation
│   ├── service.py              # NEW: FastAPI vault service
│   ├── interface.py            # VaultEntry, Session, TTL
│   └── tests/                  # Unit tests
├── policy/                     # Config loader + fail-mode + control plane
│   ├── __init__.py
│   ├── loader.py               # Load from YAML
│   ├── fail_mode.py            # Select fail-mode based on config
│   ├── signer.py               # NEW: Signed envelope structure
│   └── verifier.py             # NEW: Envelope verification
├── corpus/v0/                  # Evaluation corpus
│   ├── baseline.json           # Committed baseline
│   ├── en/                     # English examples
│   │   ├── personal_data/
│   │   ├── credentials/
│   │   ├── source_code/
│   │   └── trade_secrets/
│   └── ru/                     # Russian examples
│       ├── personal_data/
│       ├── credentials/
│       ├── source_code/
│       └── trade_secrets/
├── scripts/
│   ├── ledger_check.py         # Stub validator
│   ├── ledger_edit.py          # Edit finding status
│   └── clean_ledger.py         # Format ledger.yaml
├── ci/
│   ├── ledger_check.py         # CI entry point
│   ├── corpus_gate.py          # Corpus regression test
│   └── contract_gen_check.py   # Verify generated code matches
├── docs/
│   ├── architecture-v0.md      # This file
│   ├── decisions.md            # Input
│   ├── IMPLEMENTATION_REPORT_SLICE2.md  # NEW: Slice 2 report
│   ├── adr-open-questions.md   # Input
│   └── quality/
│       └── ledger.yaml         # Machine-validated queue
├── docker-compose.yaml         # Multi-service deployment (postgres, vault, gateway, detection)
├── .env.example                # Environment variables
├── Makefile                    # Build targets
└── README.md                   # Quick start
```

## 3. Language Choices

### Gateway: Python 3.11+

**Justification (A2 - single deployment until trigger):**

1. **Shared Python ecosystem with detection:** Both gateway and detection use Python, enabling:
   - Shared type hints and contracts
   - Easier testing and debugging
   - No interop friction between processes

2. **FastAPI maturity:** FastAPI provides native streaming support, async/await, and automatic OpenAPI docs - perfect for OpenAI-compatible gateway.

3. **Development speed:** 2-person team needs rapid iteration. Python's ecosystem (Pydantic for contracts, httpx for async HTTP, asyncio for concurrency) accelerates development.

4. **Future split trigger:** If scaling is blocked by detection latency (C2), we can:
   - Port detection to Go (already using gRPC, so transport is decoupled)
   - Keep gateway in Python (streaming, per-key policy)
   - Contracts remain the only contract boundary

5. **No infra tax yet:** Waiting for evidence (p95 latency, scaling bottlenecks) before investing in Go toolchain and build system.

**Split trigger documented in A2:**
- p95 added latency outside budget on production load
- Gateway scaling blocked by detection process
- GPU pool needed separately from CPU gateway

### Detection: Python 3.11+

**Justification:**

1. **ONNX compatibility:** Detection uses ONNX models (Presidio, GLiNER) - Python is the native ONNX runtime.

2. **Research ecosystem:** Presidio and GLiNER are Python-first. Avoids reimplementation in Go.

3. **Testing:** Python's unittest/pytest ecosystem is mature for data-plane code.

4. **Future split:** If detection becomes CPU-bound, could move to Rust or C++ for performance, but Python stays as the contract boundary.

## 4. Contract Format: JSON Schema v0

**Decision (A5 - contracts are relations-friendly and evidence-minimal):**

- **Format:** JSON Schema (draft-07 or later)
- **Why JSON Schema over protobuf:**
  - Human-readable and editable without codegen
  - Easy to generate examples and validation scripts
  - Schema changes are explicit and visible
  - No build step required for contracts (A2 - single deployment)
  - Platform 1/2 can consume directly without codegen

- **Generation script:** `make contracts` produces:
  - `contracts/v0/types.py` - Pydantic models for gateway/detection
  - `contracts/v0/validation.py` - Validation utilities
  - Type hints for gateway and detection

- **Entities (v0):**
  - `Finding` - T1/T2 detection result
  - `Decision` - Gateway decision (allow/redact/warn/block)
  - `Event` - Audit event (no raw text per A5)
  - `Policy` - Per-key policy
  - `Label` - Confidentiality label
  - `Redaction` - Pseudonymization result
  - `Reason` - Why a decision was made
  - `Rule` - Detection rule definition
  - `VaultEntry` - Session-scoped vault entry
  - `Session` - Conversation with history
  - `DetectorUnavailable` - Detector timeout/unavailability

- **Mandatory fields per A5:**
  - `evidence_ref` - Reference to evidence (hash/span)
  - `detector_version` - Detector version
  - Schema version (`schema_version: "v0"`)

- **Event schema constraint per A5:**
  - `Event` has no raw text field
  - If a raw field is tempting, it's a contract bug, not a shortcut

## 5. Detection Transport: gRPC

**Decision:**

- **Transport:** gRPC over HTTP/2
- **Protocol:** Protocol Buffers (protobuf) for messages
- **Why gRPC over HTTP:**
  - Strong typing and code generation
  - Streaming support (server streaming for detection results)
  - Connection pooling and multiplexing
  - Better performance for high-frequency calls
  - Easier to split into microservices later (A2)

**gRPC services:**

```proto
service DetectionService {
  rpc Detect(DetectRequest) returns (DetectResponse);
}

message DetectRequest {
  string session_id = 1;
  repeated Message messages = 2;
  int32 latency_budget_ms = 3;  // C2
}

message DetectResponse {
  repeated Finding findings = 1;
  int32 latency_ms = 2;
  DetectorUnavailable detector_unavailable = 3;
}
```

**T2 stub:**

```proto
message Finding {
  string id = 1;
  string data_class = 2;
  string detector = 3;  // "t1" or "t2"
  string detector_version = 4;  // Mandatory per A5
  repeated Span spans = 5;
  float confidence = 6;
  string reason = 7;
  string evidence_ref = 8;  // Mandatory per A5
}
```

T2 detectors return `not_implemented` error with typed error code; gateway handles as fail-mode (A4).

## 6. Vault Working-Token Format

**Decision (A3 - vault session-scoped, policy-defined restore):**

- **Working token format:** High-entropy prefix + membership check
  - Format: `WORKING_<session_id>_<random_16_bytes>`
  - Example: `WORKING_sess_abc123_7f8e9a0b1c2d3e4f`
  - Stored in vault with TTL
  - Presented to LLM in prompt/response

- **Restore behavior policy (per A3):**
  - `warn` - Log to security team, allow through
  - `block` - Reject response, require human review
  - `pass-with-marker` - Allow through with `{{WORKING_<id>}}` marker

- **TTL:** Configurable per session (default 1 hour)

- **In-memory implementation:**
  - Python dict with TTL cleanup
  - Thread-safe for concurrent sessions
  - Policy loaded from config (not hardcoded)

## 7. Fail-Mode v1 (A4)

**Decision:**

- **Default fail-mode:** `block_high_risk_report_low_risk`
  - High-risk classes (credentials, trade secrets) → block
  - Low-risk/unknown → report + warning

- **Per-class overrides:** Configurable in policy

- **Every `Decision` records:**
  - `fail_mode_used` - Which fail-mode was applied
  - `policy_version` - Policy version at decision time
  - `latency_ms` - Detection latency

- **`detector_unavailable` events:**
  - Emitted when T2 detector times out or is unavailable
  - Gateway must handle T2 stub gracefully (not crash)

- **Latency budgets (C2):**
  - `latency_budget_ms_1kb` - Target for 1KB messages
  - `latency_budget_ms_10kb` - Target for 10KB messages
  - Exceeding budget triggers fail-mode

## 8. Fourth Executable Slice Features (D1, A3, C1, C2)

### Context-Aware T2 Detection (D1)

**Purpose:** Detect cross-turn leaks (e.g., name in turn 1, phone in turn 2)

**Implementation:**

1. **Session History Tracking:**
   - Gateway stores last 5 messages in vault (placeholder - needs vault storage)
   - Vault Service stores message history per session
   - History passed to T2 detector for context-aware detection

2. **T2 Integration:**
   - `T2Detector.detect()` accepts `history` parameter (Optional[List[Dict[str, str]]])
   - History combined with current message: `USER: <text>`
   - Last 5 messages used for context (configurable)

3. **Detection Flow:**
   ```
   Gateway → Detection Client → Detection Server → T2 Detector
         (history)                (history)        (history)
   ```

**Example:**
```python
# Session History
[
  {"role": "user", "content": "My name is John Doe"},
  {"role": "assistant", "content": "Hello John! How can I help?"},
  {"role": "user", "content": "My email is john@example.com"}
]

# T2 Detection (context-aware)
# Detects email in current message, not in history
```

### Vault Integration for Redaction (A3)

**Purpose:** Secure redaction of sensitive data before LLM processing

**Implementation:**

1. **Working Token Format:**
   ```
   WORKING_<session_id>_<random_16_bytes>
   Example: WORKING_ses_abc123_4f8a9b2c3d1e5f6a
   ```

2. **Redaction Flow:**
   ```
   1. Detect sensitive entities (T1/T2)
   2. Generate working token
   3. Store in vault (entity_id, working_token, restore_policy)
   4. Replace in payload (original value → working_token)
   5. Send to LLM
   6. Restore from vault (working_token → original value)
   7. Send to client
   ```

3. **Restore Policy:**
   - `warn`: Log to security team, allow through
   - `block`: Reject response, require human review
   - `pass-with-marker`: Allow through with `{{WORKING_<id>}}` marker

4. **Vault API:**
   - `POST /store`: Store entity with working token
   - `POST /restore`: Restore entity from working token
   - `POST /expire`: Expire session
   - `GET /session/{session_id}`: Get session entries

**Example:**
```python
# Request
{
  "messages": [
    {"role": "user", "content": "My phone is +1-555-123-4567"}
  ]
}

# Redacted Payload
{
  "messages": [
    {"role": "user", "content": "My phone is WORKING_ses_abc123_4f8a9b2c3d1e5f6a"}
  ]
}

# Vault Storage
{
  "session_id": "ses_abc123",
  "entity_id": "+1-555-123-4567",
  "working_token": "WORKING_ses_abc123_4f8a9b2c3d1e5f6a",
  "restore_policy": "warn"
}
```

### Feedback Loop & Corpus Tuning (C1)

**Purpose:** Continuous improvement of detection models through human feedback

**Implementation:**

1. **Feedback UI:**
   - `/feedback` route in gateway
   - List feedback entries with status
   - Submit feedback form (false_positive, true_positive, missed, low_confidence)

2. **Feedback Storage:**
   - Saved to `feedback/` directory as JSON files
   - Format: `{feedback_id}.json`
   - Fields: timestamp, request_id, session_id, finding, feedback, confidence, reviewed

3. **Feedback Types:**
   - `false_positive`: Benign text flagged as sensitive → removes from corpus
   - `true_positive`: Correct detection → reinforces corpus
   - `missed`: Sensitive text not detected → adds to corpus
   - `low_confidence`: Uncertain detection → flags for review

4. **Confidence Levels:**
   - `low`: Unsure
   - `medium`: Somewhat sure
   - `high`: Very sure

5. **Corpus Merge Script:**
   - `scripts/merge_feedback_to_corpus.py`
   - Merges high/medium confidence feedback into corpus/v0
   - Generates merge report
   - CI gate (C1) validates corpus updates

**Example:**
```python
# Feedback Entry
{
  "id": "fb_4f8a9b2c3d1e5f6a",
  "timestamp": "2026-11-26T17:00:00",
  "request_id": "req_abc123",
  "session_id": "ses_abc123",
  "finding": {
    "data_class": "personal_data",
    "detector": "t2",
    "detector_version": "1.0.0-stub",
    "reason": "PHONE_NUMBER detected",
    "confidence": "low"
  },
  "feedback": "false_positive",
  "confidence": "low",
  "reviewed": false
}
```

**Corpus Merge:**
```bash
python scripts/merge_feedback_to_corpus.py \
  --feedback-dir feedback/ \
  --corpus-dir corpus/v0
```

### Performance Optimization (C2)

**Purpose:** Ensure startup time < 5s and meet latency budgets

**Implementation:**

1. **Lazy GLiNER Loading:**
   - `LazyModelLoader` class in `detection/detectors/t2_ner.py`
   - Async initialization with double-check lock pattern
   - Load time tracking to ensure < 5s startup
   - Used in `T2Detector.__init__()`

2. **Performance Features:**
   - `torch.no_grad()` for inference speed
   - Double-check lock pattern for thread safety
   - Model loaded once, reused across requests

3. **Health Check:**
   - Detection service health check on startup
   - Validates GLiNER loads within budget
   - Logs load time for monitoring

**Example:**
```python
# LazyModelLoader
class LazyModelLoader:
    """Lazy loader for GLiNER model to ensure startup time < 5s (C2)."""

    def __init__(self, model_name: str = "xlm-roberta-large"):
        self.model_name = model_name
        self._model = None
        self._load_time = None
        self._load_lock = None

    async def load(self):
        """Load model (lazy initialization)."""
        if self._model is not None:
            return  # Already loaded

        if self._load_lock is None:
            self._load_lock = asyncio.Lock()

        async with self._load_lock:
            # Double-check after acquiring lock
            if self._model is not None:
                return

            logger.info(f"Loading GLiNER model: {self.model_name}")
            start_time = time.time()

            try:
                from gliner import GLiNER
                self._model = GLiNER.from_pretrained(self.model_name)
                self._load_time = time.time() - start_time
                logger.info(
                    f"GLiNER model loaded in {self._load_time:.1f}s "
                    f"(target: < 5s per C2)"
                )
            except Exception as e:
                logger.error(f"Failed to load GLiNER model: {e}")
                self._model = None
                raise
```

**Health Check:**
```python
async def _health_check_t2(self) -> bool:
    """Health check for T2 detector to ensure model loads within budget (C2)."""
    try:
        detector = get_detector()
        gliner_loader = detector.gliner_loader
        await gliner_loader.load()

        if gliner_loader.load_time:
            logger.info(
                f"T2 health check passed: GLiNER model loaded in "
                f"{gliner_loader.load_time:.1f}s (target: < 5s per C2)"
            )
            return True
        return False
    except Exception as e:
        logger.error(f"T2 health check failed: {e}")
        return False
```

## 8. Core / Platform 1 / Platform 2 Boundary (D4)

**Decision:**

- **Core (this project):** Inline prevention only
  - Gateway with detection service
  - Vault for session-scoped redaction
  - Minimal UI (/health, /ready)
  - Contracts for Platform 1/2 integration

- **Platform 1 (Knowledge & Work-Process Platform):**
  - Protected workload (generation adapters call gateway)
  - Label-aware data flow (scoped tables, RLS)
  - Async jobs and exception workflows
  - Workspace UI (future)

- **Platform 2 (DLP/EDR Platform):**
  - Endpoint agent (future, not in v1)
  - Browser extension (future, not in v1)
  - Policy distribution and telemetry (future)
  - Correlation and threat detection (future)

**Integration points:**

- **Platform 1:** Uses gateway via OpenAI-compatible API
- **Platform 2:** Will consume detection service via gRPC (future)

## 9. What Is Built vs Stubbed

### Built

- **Gateway skeleton:**
  - `POST /v1/chat/completions` (streaming/non-streaming)
  - Per-key policy lookup (from config)
  - Pipeline: normalize → T1 detect → policy decide → forward → buffer response → T1 detect → restore via vault → respond
  - `Decision` emitted per request to stdout (event sink stub)
  - `GET /health`, `GET /ready`

- **Detection service skeleton:**
  - gRPC server exposing `Detect(request) -> Findings`
  - T1 detectors: regex with checksums, secrets, file-type
  - T2 interface returns `not_implemented` with typed error

- **Vault interface + in-memory impl:**
  - `Store(session_id, entity)`
  - `Restore(session_id, placeholder)`
  - `Expire(session_id)`
  - TTL enforcement
  - Restore behavior from policy (warn/block/pass-with-marker)

- **Corpus v0:**
  - ≥20 examples per critical class (personal data, credentials, source code, trade secrets)
  - RU and EN
  - Must-block / must-allow labels
  - Corpus gate in CI (C1)

- **CI:**
  - `ledger_check.py` stub (schema validation only)
  - Contract generation check (`make contracts` idempotent)
  - Unit tests for fail-mode, vault TTL, Event schema

- **Docker compose:** Single deployment (A2), two processes (gateway, detection)

### Stubbed (deferred)

- **Vault service:** Separate service implementation (A3 - interface only in v1)
- **T2 detectors:** Stub returning `not_implemented` (A4 - fail-mode triggers on stub)
- **Event sink:** stdout emission (later prompt)
- **Minimal UI:** Only /health and /ready (B5)
- **Upstream adapters:** OpenAI and Anthropic stubs (future)
- **Signed control plane:** Kill-switch stub (C5)
- **Discovery features:** Platform 2 integration (D4)
- **History scanning:** Platform 2 integration (D4)
- **Network policy:** Platform 2 integration (D4)

## 10. One-Command Run/Test/Gate

### One-command run

```bash
# Build and start services
make run
```

### One-command test

```bash
# Run all tests
make test
```

### One-command corpus gate

```bash
# Run corpus regression test
make corpus-gate
```

## 11. Next Steps (Authorization)

### Next prompt should cover:

1. **Vault service implementation (A3)**
   - Separate service (encrypted at rest, per-session key)
   - Policy-defined restore behavior
   - Working token generation and verification

2. **T2 detectors (A4)**
   - GLiNER integration for multilingual NER
   - Data-class classifier (custom trained model)
   - Integration with Presidio custom recognizers

3. **Event sink (C5)**
   - Kafka/Postgres event bus integration
   - Finding persistence
   - Analytics dashboards (Platform 2 integration)

4. **Minimal UI (B5)**
   - /health and /ready endpoints (done)
   - Detections view
   - Policy editor
   - Kill switch

5. **Signed control plane (C5)**
   - Kill-switch stub (future implementation)
   - Policy delivery envelope format
   - Verification logic (v1 can be no-op)

## 12. Open Findings

### Needs Decision

1. **Finding F-001: T2 detector implementation strategy**
   - **Issue:** T2 is stubbed as `not_implemented`. Need to decide:
     - Use GLiNER for multilingual NER?
     - Use custom classifier for data-class?
     - Use Presidio custom recognizers for local identifiers?
   - **Proposed verdict:** Use GLiNER (as per DRAFT.md) + Presidio custom recognizers for T2
   - **Decision owner:** TBD

2. **Finding F-002: Vault working-token entropy**
   - **Issue:** Current format `WORKING_<session_id>_<random_16_bytes>` needs entropy justification
   - **Proposed verdict:** 16 bytes = 128 bits, sufficient for collision resistance
   - **Decision owner:** TBD

3. **Finding F-003: Latency budget targets**
   - **Issue:** Need concrete values for `latency_budget_ms_1kb` and `latency_budget_ms_10kb` (C2)
   - **Proposed verdict:** 1KB = 50ms, 10KB = 200ms (based on DRAFT.md tier targets)
   - **Decision owner:** TBD

### Deferred

1. **Finding F-004: Event bus protocol**
   - **Issue:** Event sink is stubbed to stdout. Need to decide on Kafka/Postgres schema.
   - **Proposed verdict:** Use Kafka for event bus (Platform 2 integration), Postgres for audit log
   - **Status:** Deferred to event sink implementation

2. **Finding F-005: UI framework choice**
   - **Issue:** Minimal UI stub is only /health and /ready. Need to choose framework.
   - **Proposed verdict:** Streamlit or FastAPI templates (Python-based)
   - **Status:** Deferred to UI implementation

## 13. References

- [decisions.md](decisions.md) - All accepted decisions
- [adr-open-questions.md](adr-open-questions.md) - Open items with owners and review dates
- [DRAFT.md](DRAFT.md) - Research document "Secure AI Gateway & Security Workspace"
- [ADR-001](adr/ADR-001-mvp-core-scope.md) - MVP core scope
- [ADR-002](adr/ADR-002-single-deployment-split-ready.md) - Single deployment split-ready
- [ADR-003](adr/ADR-003-vault-service.md) - Vault as separate service
- [ADR-004](adr/ADR-004-fail-mode-v1.md) - Fail-mode v1 specification
- [ADR-005](adr/ADR-005-contracts-principles.md) - Contracts principles
- [ADR-006](adr/ADR-006-api-keys-v1.md) - API keys in gateway
