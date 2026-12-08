# SAIGA Operator Guide

**Version:** 0.1.0
**Last Updated:** 2026-11-26

## Table of Contents

1. [Overview](#overview)
2. [Architecture Overview](#architecture-overview)
3. [Installation & Setup](#installation--setup)
4. [Running Services](#running-services)
5. [Dashboard & UI](#dashboard--ui)
6. [Detection Pipeline](#detection-pipeline)
7. [Vault Integration](#vault-integration)
8. [Feedback Loop](#feedback-loop)
9. [Troubleshooting](#troubleshooting)
10. [Monitoring & Observability](#monitoring--observability)
11. [Security Considerations](#security-considerations)

---

## Overview

SAIGA (Secure AI Gateway & Security Workspace) is an AI protection core that secures LLM interactions by detecting and handling sensitive data before it reaches the model.

### Key Features

- **T1 Detection:** Fast, regex-based detection for common patterns
- **T2 Detection:** Context-aware NER using GLiNER and Presidio
- **Vault Integration:** Secure redaction and restoration of sensitive data
- **Feedback Loop:** Continuous improvement of detection models
- **Operator Dashboard:** Real-time monitoring and control

### Architecture

```
┌─────────────┐
│   Client    │
└──────┬──────┘
       │
       ▼
┌─────────────────────────────────────┐
│   AI Protection Core Gateway        │
│   - T1 Detection                    │
│   - T2 Detection (context-aware)    │
│   - Vault Redaction                 │
│   - Fail-mode handling              │
└──────┬──────────────────────────────┘
       │
       ├───► Detection Service (gRPC)
       │    - T1 Detectors
       │    - T2 Detectors (Presidio + GLiNER)
       │
       ├───► Vault Service (REST)
       │    - Working tokens
       │    - Entity storage
       │
       └───► Upstream LLM Providers
            - OpenAI
            - Anthropic
            - Google Gemini
```

---

## Architecture Overview

### Components

#### 1. Gateway (`gateway/main.py`)

**Responsibilities:**
- OpenAI-compatible API endpoint
- Orchestration of detection pipeline
- Vault integration for redaction/restore
- Fail-mode enforcement (A4)
- Event logging and audit trail

**Key Functions:**
- `chat_completions()`: Main request handler
- `redact_request()`: Generate tokens and redact payload
- `restore_response()`: Restore tokens from vault
- `detect_t1()`: T1 detection (fast, regex-based)
- `apply_fail_mode()`: Determine action (block/warn)

**Configuration:**
```bash
export GATEWAY_PORT=8000
export DETECTION_SERVICE_URL=http://localhost:50051
export VAULT_TTL_SECONDS=3600
export FAIL_MODE_DEFAULT=block_high_risk_report_low_risk
export LATENCY_BUDGET_MS_1KB=50
export LATENCY_BUDGET_MS_10KB=200
```

#### 2. Detection Service (`detection/server.py`)

**Responsibilities:**
- gRPC service for detection requests
- T1 detection (regex, checksums, secrets, file-type)
- T2 detection (context-aware NER)
- Health checks

**Key Functions:**
- `Detect()`: Main detection endpoint
- `detect_t1_stub()`: Run all T1 detectors
- `detect_t2_stub()`: Run T2 detectors with history
- `_health_check_t2()`: Validate GLiNER loads within 5s

**Configuration:**
```bash
export DETECTION_PORT=50051
export LOG_LEVEL=INFO
```

#### 3. Vault Service (`vault/service.py`)

**Responsibilities:**
- Store working tokens
- Restore original values
- Manage session expiration
- Encryption at rest

**API Endpoints:**
- `POST /store`: Store entity with working token
- `POST /restore`: Restore entity from working token
- `POST /expire`: Expire session
- `GET /session/{session_id}`: Get session entries

**Working Token Format:**
```
WORKING_<session_id>_<random_16_bytes>
```

**Example:**
```
WORKING_ses_abc1234567890123_4f8a9b2c3d1e5f6a
```

#### 4. T2 Detectors (`detection/detectors/t2_ner.py`)

**Responsibilities:**
- Multilingual NER using GLiNER
- Entity classification
- Context-aware detection (last 5 messages)

**Performance Optimization:**
- Lazy model loading (startup < 5s)
- torch.no_grad() for inference speed
- Double-check lock pattern for thread safety

**Supported Entities:**
- PERSON
- EMAIL
- PHONE
- DOCUMENT
- IDENTIFICATION
- CONTACT

---

## Installation & Setup

### Prerequisites

- Python 3.11+
- Docker (optional, for Vault Service)
- PostgreSQL (optional, for event sink)

### Step 1: Clone Repository

```bash
git clone <repository-url>
cd saiga
```

### Step 2: Install Dependencies

```bash
# Using uv (recommended)
uv sync

# Or using pip
pip install -r requirements.txt
```

### Step 3: Configure Environment

Create `.env` file:

```bash
# Gateway
export GATEWAY_PORT=8000
export DETECTION_SERVICE_URL=http://localhost:50051
export VAULT_TTL_SECONDS=3600
export FAIL_MODE_DEFAULT=block_high_risk_report_low_risk
export FAIL_MODE_HIGH_RISK_CLASSES="credentials,trade_secrets,export_controlled"
export LATENCY_BUDGET_MS_1KB=50
export LATENCY_BUDGET_MS_10KB=200
export LOG_LEVEL=INFO

# Detection Service
export DETECTION_PORT=50051

# Vault Service (if running separately)
export VAULT_PORT=8080
export VAULT_DATABASE_URL=postgresql://user:pass@localhost:5432/vault

# Upstream LLMs (optional)
export OPENAI_API_KEY=sk-...
export ANTHROPIC_API_KEY=sk-ant-...
export GOOGLE_API_KEY=...
```

### Step 4: Start Services

#### Option 1: All Services (Recommended)

```bash
# Terminal 1: Detection Service
python detection/server.py

# Terminal 2: Vault Service
python vault/service.py

# Terminal 3: Gateway
python gateway/main.py
```

#### Option 2: Docker Compose

```bash
# Create docker-compose.yml (see below)
docker-compose up -d
```

### Step 5: Verify Installation

```bash
# Check Gateway health
curl http://localhost:8000/health
curl http://localhost:8000/ready

# Check Detection Service health
curl http://localhost:50051/health

# Check Vault Service health
curl http://localhost:8080/health
```

Expected response:
```json
{"status": "healthy"}
```

---

## Running Services

### Detection Service

```bash
cd detection
python server.py
```

**Output:**
```
2026-11-26 17:00:00 - __main__ - INFO - Detection service starting on port 50051
2026-11-26 17:00:00 - __main__ - INFO - Running T2 detector health check...
2026-11-26 17:00:05 - __main__ - INFO - GLiNER model loaded in 4.2s (target: < 5s per C2)
2026-11-26 17:00:05 - __main__ - INFO - T2 health check passed: GLiNER model loaded in 4.2s
```

### Vault Service

```bash
cd vault
python service.py
```

**Output:**
```
2026-11-26 17:00:00 - __main__ - INFO - Vault service starting on port 8080
2026-11-26 17:00:00 - __main__ - INFO - Starting Vault database connection...
```

### Gateway

```bash
cd gateway
python main.py
```

**Output:**
```
2026-11-26 17:00:00 - __main__ - INFO - Gateway starting up...
2026-11-26 17:00:00 - __main__ - INFO - Detection service URL: http://localhost:50051
2026-11-26 17:00:00 - __main__ - INFO - Fail mode default: block_high_risk_report_low_risk
2026-11-26 17:00:00 - __main__ - INFO - High-risk classes: ['credentials', 'trade_secrets', 'export_controlled']
2026-11-26 17:00:00 - __main__ - INFO - Uvicorn running on http://0.0.0.0:8000
```

### Docker Compose (Optional)

Create `docker-compose.yml`:

```yaml
version: '3.8'

services:
  detection:
    build: ./detection
    ports:
      - "50051:50051"
    environment:
      - DETECTION_PORT=50051
      - LOG_LEVEL=INFO
    volumes:
      - ./detection:/app
    command: python server.py

  vault:
    build: ./vault
    ports:
      - "8080:8080"
    environment:
      - VAULT_PORT=8080
      - VAULT_DATABASE_URL=postgresql://user:pass@db:5432/vault
    depends_on:
      - db

  db:
    image: postgres:15
    environment:
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=pass
      - POSTGRES_DB=vault
    volumes:
      - postgres_data:/var/lib/postgresql/data

  gateway:
    build: ./gateway
    ports:
      - "8000:8000"
    environment:
      - GATEWAY_PORT=8000
      - DETECTION_SERVICE_URL=http://detection:50051
      - VAULT_TTL_SECONDS=3600
    depends_on:
      - detection
      - vault
    volumes:
      - ./gateway:/app

volumes:
  postgres_data:
```

Run:
```bash
docker-compose up -d
```

---

## Dashboard & UI

### Main Dashboard

**URL:** `http://localhost:8000/`

Shows:
- Recent detections
- Decision summary
- Fail-mode statistics

### Detections Page

**URL:** `http://localhost:8000/detections`

Shows:
- List of recent decisions
- Findings details
- Request/response metadata

### Switches Page

**URL:** `http://localhost:8000/switches`

Shows:
- Kill switch status
- Fail-mode configuration
- High-risk class settings

### Overrides Page

**URL:** `http://localhost:8000/overrides`

Shows:
- Override queue (for future implementation)

### Feedback Loop

**URL:** `http://localhost:8000/feedback`

Shows:
- Feedback entries
- Submit feedback form
- Statistics

---

## Detection Pipeline

### T1 Detection (Fast, Regex-Based)

**Purpose:** Quick detection of common patterns

**Detectors:**
1. **Regex Detector:** Email, phone, passport patterns
2. **Checksum Detectors:** Luhn, IBAN, INN validation
3. **Secrets Detector:** Entropy-based secret detection
4. **File-Type Detector:** MIME type sniffing

**Latency Budget:** 50ms for 1KB text

**Example:**
```python
# Request
{"messages": [{"role": "user", "content": "My phone is +1-555-123-4567"}]}

# T1 Findings
[
    {
        "id": "find_req_abc123_0",
        "data_class": "personal_data",
        "detector": "t1",
        "detector_version": "1.0.0",
        "confidence": 0.95,
        "spans": [{"start": 13, "end": 27}],
        "reason": "PHONE_NUMBER detected with 0.95 confidence",
    }
]
```

### T2 Detection (Context-Aware NER)

**Purpose:** Deep semantic detection with context awareness

**Detectors:**
1. **Presidio:** Entity recognition (PERSON, EMAIL, PHONE, etc.)
2. **GLiNER:** Multilingual NER with custom labels

**Context-Aware Detection (D1):**
- Passes last 5 messages to T2 detector
- Detects cross-turn leaks (e.g., name in turn 1, phone in turn 2)

**Latency Budget:** 200ms for 10KB text

**Example:**
```python
# Session History
[
    {"role": "user", "content": "My name is John Doe"},
    {"role": "assistant", "content": "Hello John! How can I help?"},
    {"role": "user", "content": "My email is john@example.com"},
]

# T2 Findings
[
    {
        "id": "find_req_abc123_2",
        "data_class": "personal_data",
        "detector": "t2",
        "detector_version": "1.0.0-stub",
        "confidence": 0.92,
        "spans": [{"start": 13, "end": 31}],
        "reason": "EMAIL detected with 0.92 confidence",
    }
]
```

### Fail-Mode Handling (A4)

**Default:** `block_high_risk_report_low_risk`

**Behavior:**
- **High-risk classes** (credentials, trade_secrets, export_controlled):
  - If found: **BLOCK** request
  - If not found: **WARN** (log and continue)
- **Other classes** (personal_data):
  - Always **WARN** (log and continue)

**High-Risk Classes:**
```
credentials,trade_secrets,export_controlled
```

**Example Fail-Mode Decision:**
```python
# Findings
[
    {"data_class": "credentials", "confidence": 0.95},  # HIGH-RISK
    {"data_class": "personal_data", "confidence": 0.85},  # LOW-RISK
]

# Fail-Mode Action
{
    "action": "block",
    "fail_mode": "block_high_risk_report_low_risk",
    "reason": "High-risk class 'credentials' detected",
}
```

---

## Vault Integration

### Redaction Flow (A3)

1. **Detect:** Detection service finds sensitive entities
2. **Generate Token:** Gateway creates `WORKING_<session_id>_<random>`
3. **Store in Vault:** Vault stores original value with token
4. **Replace in Payload:** Gateway replaces entity with token
5. **Send to LLM:** LLM receives redacted payload
6. **Restore from Vault:** Gateway restores original values from vault
7. **Send to Client:** Client receives original response

### Example Redaction

**Request:**
```json
{
  "messages": [
    {"role": "user", "content": "My phone is +1-555-123-4567"}
  ]
}
```

**T2 Findings:**
```json
[
  {
    "id": "find_req_abc123_0",
    "data_class": "personal_data",
    "detector": "t2",
    "confidence": 0.95,
    "spans": [{"start": 13, "end": 27}],
    "reason": "PHONE_NUMBER detected"
  }
]
```

**Redacted Payload:**
```json
{
  "messages": [
    {"role": "user", "content": "My phone is WORKING_ses_abc123_4f8a9b2c3d1e5f6a"}
  ]
}
```

**Vault Storage:**
```
Session: ses_abc123
Entity: +1-555-123-4567
Token: WORKING_ses_abc123_4f8a9b2c3d1e5f6a
Restore Policy: warn
```

**Response:**
```json
{
  "id": "req_abc123",
  "choices": [
    {
      "message": {
        "role": "assistant",
        "content": "I can help with that. What would you like to do with your phone number?"
      }
    }
  ]
}
```

**Restored Response:**
```json
{
  "id": "req_abc123",
  "choices": [
    {
      "message": {
        "role": "assistant",
        "content": "I can help with that. What would you like to do with your phone number?"
      }
    }
  ]
}
```

### Vault API Usage

**Store Entity:**
```bash
curl -X POST http://localhost:8080/store \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "ses_abc123",
    "entity_id": "+1-555-123-4567",
    "restore_policy": "warn"
  }'
```

**Restore Entity:**
```bash
curl -X POST http://localhost:8080/restore \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "ses_abc123",
    "working_token": "WORKING_ses_abc123_4f8a9b2c3d1e5f6a"
  }'
```

**Get Session Entries:**
```bash
curl -X GET http://localhost:8080/session/ses_abc123
```

---

## Feedback Loop

### Purpose (C1)

Continuous improvement of detection models through human feedback.

### How It Works

1. **Detection Occurs:** Gateway detects sensitive entities
2. **User Review:** Operator reviews detections in dashboard
3. **Feedback Submission:** Operator marks as false_positive, true_positive, etc.
4. **Feedback Storage:** Saved to `feedback/` directory
5. **Corpus Merge:** Script merges high-confidence feedback into corpus
6. **CI Gate:** Corpus updates trigger CI gate

### Feedback Types

| Type | Description | Effect on Corpus |
|------|-------------|------------------|
| `false_positive` | Benign text flagged as sensitive | Removes from corpus |
| `true_positive` | Correct detection | Reinforces corpus |
| `missed` | Sensitive text not detected | Adds to corpus |
| `low_confidence` | Uncertain detection | Flags for review |

### Confidence Levels

| Level | Description |
|-------|-------------|
| `low` | Unsure |
| `medium` | Somewhat sure |
| `high` | Very sure |

### Submitting Feedback

**Via Dashboard:**
1. Go to `http://localhost:8000/feedback`
2. Click on a detection entry
3. Fill out feedback form
4. Submit

**Via API:**
```bash
curl -X POST http://localhost:8000/feedback/{feedback_id}/submit \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "feedback=false_positive&confidence=high"
```

### Merging Feedback to Corpus

**Script:**
```bash
python scripts/merge_feedback_to_corpus.py \
  --feedback-dir feedback/ \
  --corpus-dir corpus/v0
```

**Output:**
```markdown
# Feedback Merge Report

**Generated:** 2026-11-26T17:00:00

## Statistics

- Total feedback entries: 10
- High/medium confidence: 7
- Successfully merged: 5
- Not merged (low confidence): 2
- Errors: 0

## Merged Feedback Entries

### Errors

[none]
```

### Feedback Directory Structure

```
feedback/
├── fb_4f8a9b2c3d1e5f6a.json
├── fb_5b2c3d1e4f6a7b8c.json
└── ...
```

**Example Feedback Entry:**
```json
{
  "id": "fb_4f8a9b2c3d1e5f6a",
  "timestamp": "2026-11-26T17:00:00",
  "request_id": "req_abc123",
  "session_id": "ses_abc123",
  "finding": {
    "data_class": "personal_data",
    "detector": "t2",
    "detector_version": "1.0.0-stub",
    "reason": "PHONE_NUMBER detected with 0.95 confidence",
    "confidence": "low"
  },
  "feedback": "false_positive",
  "confidence": "low",
  "reviewed": false
}
```

---

## Troubleshooting

### Detection Service Not Starting

**Symptom:** `ModuleNotFoundError: No module named 'gliner'`

**Solution:**
```bash
uv sync
# Or
pip install gliner presidio-anonymizer presidio-analyzer
```

**Symptom:** GLiNER model fails to load

**Solution:**
- Check internet connection (model downloads from Hugging Face)
- Check disk space (model is ~1.2GB)
- Check GPU availability (optional, CPU is supported)

### Gateway Connection Errors

**Symptom:** `Connection refused` to detection service

**Solution:**
```bash
# Check if detection service is running
curl http://localhost:50051/health

# If not running, start it:
python detection/server.py
```

**Symptom:** `gRPCError: Deadline Exceeded`

**Solution:**
- Increase latency budget:
```bash
export LATENCY_BUDGET_MS_10KB=500
```

### Vault Service Issues

**Symptom:** `Database connection failed`

**Solution:**
- Check PostgreSQL is running
- Check database credentials
- Check database exists:
```bash
psql -U user -d vault
```

**Symptom:** Working tokens not restoring

**Solution:**
- Check session TTL:
```bash
export VAULT_TTL_SECONDS=3600
```
- Check session exists in vault:
```bash
curl http://localhost:8080/session/ses_abc123
```

### High False Positive Rate

**Solution:**
1. **Review Feedback:** Submit false positives to improve corpus
2. **Adjust Confidence Threshold:** Lower threshold in Presidio config
3. **Custom Recognizers:** Add custom regex patterns
4. **Review T2 Labels:** Adjust GLiNER labels

### High Latency

**Solution:**
1. **T1 Detection:** Check T1 latency budget
2. **T2 Detection:** Check GLiNER load time
3. **Vault Operations:** Check database performance
4. **Model Caching:** Ensure GLiNER is loaded once

### Kill Switch Active

**Symptom:** All requests blocked

**Solution:**
1. Check switch status:
```bash
curl http://localhost:8000/switches
```
2. Toggle off via API:
```bash
curl -X POST http://localhost:8000/switches/kill
```

---

## Monitoring & Observability

### Logging

**Log Levels:**
- `DEBUG`: Detailed diagnostics
- `INFO`: General information
- `WARNING`: Warnings (e.g., model not loaded)
- `ERROR`: Errors (e.g., detection failed)

**Example Logs:**
```
2026-11-26 17:00:00 - gateway - INFO - Request completed: 2 findings, action=block
2026-11-26 17:00:00 - detection - INFO - T2 detection complete: 2 findings, latency=180ms
2026-11-26 17:00:00 - vault - INFO - Entity stored: +1-555-123-4567 -> WORKING_...
```

### Metrics

**Gateway Metrics:**
- `requests_total`: Total requests
- `requests_blocked`: Requests blocked by fail-mode
- `requests_warned`: Requests warned
- `detection_latency_ms`: Detection latency
- `redaction_latency_ms`: Redaction latency

**Detection Metrics:**
- `t1_findings_total`: Total T1 findings
- `t2_findings_total`: Total T2 findings
- `gliner_load_time_s`: GLiNER load time

**Vault Metrics:**
- `vault_operations_total`: Total vault operations
- `vault_latency_ms`: Vault operation latency

### Health Checks

**Gateway:**
```bash
curl http://localhost:8000/health
# {"status": "healthy"}
```

**Gateway Ready:**
```bash
curl http://localhost:8000/ready
# {"status": "ready"}
```

**Detection Service:**
```bash
curl http://localhost:50051/health
# {"status": "ok"}
```

### Event Logging

All decisions and findings are logged to the event sink (PostgreSQL).

**Query Recent Decisions:**
```sql
SELECT * FROM decisions ORDER BY occurred_at DESC LIMIT 10;
```

**Query Findings by Decision:**
```sql
SELECT * FROM findings WHERE decision_id = 'dec_abc123';
```

---

## Security Considerations

### Encryption at Rest

Vault Service encrypts all entities at rest using AES-256-GCM.

### Encryption in Transit

All services communicate over HTTP (not HTTPS). For production, enable TLS:

```bash
# Gateway
uvicorn main:app --host 0.0.0.0 --port 8000 --ssl-keyfile key.pem --ssl-certfile cert.pem

# Detection Service
uvicorn server:server --host 0.0.0.0 --port 50051 --ssl-keyfile key.pem --ssl-certfile cert.pem
```

### API Key Security

API keys are stored in environment variables. Rotate keys regularly:

```bash
export API_KEY_1=$(openssl rand -hex 32)
export API_KEY_2=$(openssl rand -hex 32)
```

### Kill Switch

Kill switch is signed per C5. Verify signature before toggling.

### Audit Logging

All decisions and findings are logged with:
- Request ID
- Session ID
- Actor (API key)
- Timestamp
- Findings
- Action taken

### Fail-Mode Safety

Fail-mode is never bypassed. Even in error conditions, gateway logs and blocks if high-risk class is detected.

### Model Security

GLiNER model is downloaded from Hugging Face. Verify model hash before loading.

---

## Appendix

### A. Configuration Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `GATEWAY_PORT` | 8000 | Gateway port |
| `DETECTION_SERVICE_URL` | `http://localhost:50051` | Detection service URL |
| `VAULT_TTL_SECONDS` | 3600 | Vault session TTL |
| `FAIL_MODE_DEFAULT` | `block_high_risk_report_low_risk` | Default fail-mode |
| `FAIL_MODE_HIGH_RISK_CLASSES` | `credentials,trade_secrets,export_controlled` | High-risk classes |
| `LATENCY_BUDGET_MS_1KB` | 50 | T1 latency budget (1KB) |
| `LATENCY_BUDGET_MS_10KB` | 200 | T2 latency budget (10KB) |
| `LOG_LEVEL` | `INFO` | Logging level |

### B. API Reference

**Gateway API:**
- `POST /v1/chat/completions`: Chat completions endpoint
- `GET /health`: Health check
- `GET /ready`: Readiness check
- `GET /detections`: List detections
- `GET /switches`: Show switches
- `POST /switches/kill`: Toggle kill switch
- `GET /feedback`: List feedback
- `POST /feedback/{id}/submit`: Submit feedback

**Detection Service API:**
- `POST /Detect`: Detect sensitive content (gRPC)

**Vault Service API:**
- `POST /store`: Store entity
- `POST /restore`: Restore entity
- `POST /expire`: Expire session
- `GET /session/{session_id}`: Get session entries

### C. File Structure

```
saiga/
├── contracts/           # gRPC contracts
│   └── v0/
├── detection/           # Detection service
│   ├── detectors/
│   │   ├── t1_*.py
│   │   └── t2_ner.py
│   └── server.py
├── gateway/             # Gateway
│   ├── main.py
│   └── templates/
├── vault/               # Vault service
│   └── service.py
├── docs/                # Documentation
│   ├── decisions.md
│   ├── architecture-v0.md
│   └── OPERATOR_GUIDE.md
├── feedback/            # Feedback entries
├── scripts/             # Utility scripts
│   └── merge_feedback_to_corpus.py
└── README.md
```

### D. Support

**Issues:** [GitHub Issues](https://github.com/your-org/saiga/issues)
**Documentation:** [docs/](docs/)
**Decisions:** [docs/decisions.md](docs/decisions.md)

---

**End of Operator Guide**

---

## Fingerprint Index (C4) — NEW

### Purpose

The fingerprint index enables exact-match protection for known secrets (source code snippets, trade secret formulas) using SimHash.

### Configuration

**Environment Variables:**
```bash
FINGERPRINT_DB_URL=postgresql://saiga:saiga@localhost:5432/saiga
FINGERPRINT_THRESHOLD=3  # Hamming distance threshold (90% similarity)
```

### Adding Fingerprints

**Via API:**
```bash
curl -X POST http://localhost:8000/api/fingerprints \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Trade Secret Formula",
    "content": "my secret formula is 42+42=84",
    "data_class": "trade_secrets",
    "tags": "test"
  }'
```

**Via UI:**
1. Navigate to `/admin/fingerprints`
2. Enter fingerprint details
3. Click "Add Fingerprint"

### Detection

Fingerprints are checked in the T1 detection pipeline. If a match exceeds the threshold (default 90%), the finding is flagged with `confidence` > 0.90.

### Performance

- Fingerprint check latency: < 5ms
- SimHash algorithm: 64-bit
- Threshold: 3-bit Hamming distance (90% similarity)

---

## Policy-as-Code (B4, C5) — NEW

### Purpose

Policy-as-Code enables structured, versioned policy management with cryptographic signing.

### Policy Structure

**Schema:** `policy/schema.json`

**Required Fields:**
- `version`: Semver format (e.g., 1.0.0)
- `api_keys`: Per-API-key configuration
- `fail_mode_default`: Default fail-mode
- `fail_mode_high_risk_classes`: High-risk data classes

**Fail Modes:**
- `block_high_risk_report_low_risk`: Default - block high-risk, warn low-risk
- `block_low_risk`: Block all detections
- `warn_only`: Only warn on detections
- `pass_through`: Allow all traffic

### Creating Policies

**Via API:**
```bash
curl -X POST http://localhost:8000/api/policies \
  -H "Content-Type: application/json" \
  -d '{
    "version": "1.0.0",
    "api_keys": {
      "key_1": {
        "actions": ["allow"],
        "fail_mode_override": null
      }
    },
    "fail_mode_default": "block_high_risk_report_low_risk",
    "fail_mode_high_risk_classes": ["credentials", "trade_secrets"],
    "kill_switch_active": false
  }'
```

**Via UI:**
1. Navigate to `/policy-editor`
2. Configure policy settings
3. Click "Validate & Save"
4. Policy is automatically signed with RSA

### Policy Signing (C5)

- Algorithm: RSA 2048 with SHA-256
- Signer: Admin (configurable)
- Verification: Gateway verifies signature before applying policy

**Environment Variables:**
```bash
POLICY_SIGNER_PRIVATE_KEY=<PEM-encoded private key>
POLICY_SIGNER_PUBLIC_KEY=<PEM-encoded public key>
```

### Applying Policies

Policies are applied on startup. To apply a new policy:
1. Sign the policy
2. Store in database
3. Restart gateway service

---

## Analytics Dashboard (B5) — NEW

### Purpose

Analytics dashboard provides visibility into detection activity, false positive rates, and trends.

### Access

Navigate to `/analytics`

### Metrics

1. **Total Detections:** Number of detections in selected period
2. **False Positives:** Warnings that were incorrect
3. **FP Rate:** False positive rate percentage
4. **Top Data Class:** Most detected data class

### Charts

1. **Detections Over Time:** Line chart showing detections per hour/day
2. **Top Data Classes:** Bar chart of data class distribution
3. **False Positive Rate:** Doughnut chart of TP vs FP
4. **Detection Trend:** Multi-line chart of detections, FP, and TP over time

### Configuration

```bash
EVENTS_DB_URL=postgresql://saiga:saiga@localhost:5432/saiga
```

---

## Troubleshooting — UPDATED

### Fingerprint Detection Not Working

**Symptoms:** Fingerprints not being detected

**Possible Causes:**
1. Fingerprint not added to database
2. Threshold too high
3. Database connection error

**Solutions:**
```bash
# Check fingerprint list
curl http://localhost:8000/api/fingerprints

# Test SimHash directly
python detection/detectors/t1_fingerprint.py

# Check database connection
psql -h localhost -U saiga -d saiga -c "SELECT * FROM fingerprints;"
```

### Policy Verification Failed

**Symptoms:** Policy signing/verification errors

**Possible Causes:**
1. Private/public key mismatch
2. Invalid policy structure
3. Signature expired

**Solutions:**
```bash
# Check keys
echo $POLICY_SIGNER_PRIVATE_KEY
echo $POLICY_SIGNER_PUBLIC_KEY

# Test verification
python policy/verifier.py

# Regenerate keys
python -c "from policy.signer import Signer; p, pu = Signer().generate_key_pair(); print(p); print(pu)"
```

### Analytics Not Loading

**Symptoms:** Charts showing "No data" or errors

**Possible Causes:**
1. No events in database
2. Database connection error
3. SQL query error

**Solutions:**
```bash
# Check events
psql -h localhost -U saiga -d saiga -c "SELECT COUNT(*) FROM decisions;"

# Check database connection
psql -h localhost -U saiga -d saiga

# Test analytics directly
python gateway/routes_analytics.py
```

### High Latency

**Symptoms:** Detection latency exceeding 5ms

**Possible Causes:**
1. Database query slow
2. Too many fingerprints
3. Network latency

**Solutions:**
```bash
# Check fingerprint count
psql -h localhost -U saiga -d saiga -c "SELECT COUNT(*) FROM fingerprints;"

# Optimize queries (add indexes)
psql -h localhost -U saiga -d saiga -c "
CREATE INDEX IF NOT EXISTS idx_fingerprints_simhash ON fingerprints(simhash);
CREATE INDEX IF NOT EXISTS idx_fingerprints_data_class ON fingerprints(data_class);
"

# Check detection latency
curl http://localhost:8000/ready
```

---

**Last Updated:** 2026-11-26 (Fifth Executable Slice)
**Maintainer:** SAIGA Team

## Local LLM Judge (E5) — Slice 6

The judge service re-evaluates grey-zone T2 findings (confidence 0.4–0.75) with a fully
local LLM, so no data leaves the deployment.

### Configuration

```bash
# .env
JUDGE_LLM_URL=http://host.docker.internal:8006   # llama.cpp endpoint
JUDGE_LLM_MODEL=Qwen3.8-27B
JUDGE_TIMEOUT_S=8
JUDGE_GREY_ZONE_LOW=0.4
JUDGE_GREY_ZONE_HIGH=0.75
```

### Starting

```bash
# 1. Start the LLM server on the host (llama.cpp or compatible)
llama-server -m models/Qwen3.8-27B.gguf --port 8006

# 2. Start the stack (judge service included)
docker compose up -d

# 3. Verify
curl http://localhost:8207/health
```

### Manual judge calls

```bash
curl -X POST http://localhost:8207/judge \
  -H "Content-Type: application/json" \
  -d '{"request_id":"req_1","text":"Project Nightingale demo slipped","candidate_class":"trade_secrets"}'
```

Verdict format: `{"is_sensitive": bool, "data_class": str, "confidence": float, "reasoning": str}`.
Judge failures are fail-open: the original finding stands.

## Data-Class Classifier (D1/B4) — Slice 6

Fine-tune the DistilBERT multi-label classifier over your corpus:

```bash
uv run python corpus/fine_tune_classifier.py \
  --corpus corpus/v0 --out corpus/models/t2_classifier --epochs 3
```

Records are `{"text": "...", "labels": ["credentials", ...]}` in `corpus/v0/*.jsonl`.
Without a trained model on disk the classifier runs in passthrough mode (no findings).
Threshold: `T2_CLASSIFIER_THRESHOLD` (default 0.55).

## Analyst Copilot (B5, Slice 6)

Open `http://localhost:8200/copilot` and ask questions like
"What was blocked in the last 24 hours?" or "What data classes are detected most?"

- Answers come from a **fixed set of read-only aggregate SQL queries** — no free-form SQL,
  no raw text (A5). The local LLM only summarizes the returned rows.
- Programmatic API:

```bash
curl -X POST http://localhost:8200/copilot/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"What data classes are detected most?"}'
```

Returns `{question, intent, rows, summary, latency_ms}`.

### Copilot troubleshooting

- **"LLM summary unavailable"** — the gateway container cannot reach `COPILOT_LLM_URL`
  (default `host.docker.internal:8006`). Ensure the LLM server runs on the host.
- **Empty rows** — analytics tables are empty; run some requests through the gateway first.
  The aggregator uses `EVENTS_DB_URL`, derived from `DATABASE_URL` if unset.
