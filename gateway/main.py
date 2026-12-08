#!/usr/bin/env python3
"""
AI Protection Core Gateway - OpenAI-compatible API.
Serves as the single deployment entry point (A2).

Fourth Executable Slice - Context-Aware T2, Vault Integration, Feedback Loop.
"""

import asyncio
import json
from datetime import datetime
import logging
import os
import time
import uuid
from typing import AsyncGenerator, Optional, Dict, Any, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status, Response
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from jinja2 import TemplateNotFound

from policy import load_policy
from gateway.vault_client import VaultClient
from gateway.detection_client import DetectionClient
from contracts.types import Event, Finding
from gateway.event_sink import get_event_sink
from upstream.openai_adapter import adapt_chat_completion as adapt_openai
from upstream.anthropic_adapter import adapt_chat_completion as adapt_anthropic
from upstream.gemini_adapter import adapt_chat_completion as adapt_gemini

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Load configuration
GATEWAY_PORT = int(os.getenv("GATEWAY_PORT", 8000))
DETECTION_SERVICE_URL = os.getenv("DETECTION_SERVICE_URL", "http://localhost:50051")
JUDGE_SERVICE_URL = os.getenv("JUDGE_SERVICE_URL", "http://localhost:8007")
JUDGE_GREY_ZONE_LOW = float(os.getenv("JUDGE_GREY_ZONE_LOW", "0.4"))
JUDGE_GREY_ZONE_HIGH = float(os.getenv("JUDGE_GREY_ZONE_HIGH", "0.75"))
VAULT_TTL_SECONDS = int(os.getenv("VAULT_TTL_SECONDS", 3600))
FAIL_MODE_DEFAULT = os.getenv("FAIL_MODE_DEFAULT", "block_high_risk_report_low_risk")
FAIL_MODE_HIGH_RISK_CLASSES = os.getenv(
    "FAIL_MODE_HIGH_RISK_CLASSES", "credentials,trade_secrets,export_controlled"
).split(",")
LATENCY_BUDGET_MS_1KB = int(os.getenv("LATENCY_BUDGET_MS_1KB", 50))
LATENCY_BUDGET_MS_10KB = int(os.getenv("LATENCY_BUDGET_MS_10KB", 200))

# Model to upstream adapter mapping
UPSTREAM_ADAPTERS = {
    "gpt-3.5-turbo": adapt_openai,
    "gpt-4": adapt_openai,
    "claude-3-opus-20240229": adapt_anthropic,
    "claude-3-sonnet-20240229": adapt_anthropic,
    "gemini-pro": adapt_gemini,
}

# Load API keys from environment
API_KEYS = {
    "key_1": os.getenv("API_KEY_1", "sk-ai-protection-test-key-1"),
    "key_2": os.getenv("API_KEY_2", "sk-ai-protection-test-key-2"),
}

# Load policy
POLICY = load_policy()

# Initialize clients
vault_client = VaultClient(ttl=VAULT_TTL_SECONDS)
detection_client = DetectionClient(DETECTION_SERVICE_URL)
from gateway.judge_client import JudgeClient

judge_client = JudgeClient(JUDGE_SERVICE_URL)

# Initialize event sink
event_sink = get_event_sink()

# Initialize templates
templates = Jinja2Templates(directory="gateway/templates")

# Global event counter for event IDs
event_counter = 0


async def redact_request(
    payload: Dict[str, Any],
    findings: List[Finding],
    session_id: str,
) -> tuple[Dict[str, Any], Dict[str, str]]:
    """
    Redact sensitive findings from request using working tokens (A3).
    Returns (redacted_payload, token_map) where token_map maps tokens to original values.

    Flow:
    1. Generate working tokens for each finding
    2. Store in vault
    3. Replace original values with tokens in payload
    """
    redacted_payload = payload.copy()
    token_map: Dict[str, str] = {}

    # Track tokens per message to avoid duplicate replacements
    message_tokens: Dict[int, Dict[str, str]] = {}

    for finding in findings:
        # Findings are contract dicts (evidence_ref.spans carry char offsets)
        if isinstance(finding, dict):
            finding_id = finding.get("finding_id", "unknown")
            evidence = finding.get("evidence_ref", {}) or {}
            spans = evidence.get("spans", []) or []
        else:
            finding_id = getattr(finding, "finding_id", "unknown")
            evidence = getattr(finding, "evidence_ref", {}) or {}
            spans = evidence.get("spans", []) or []

        if not spans:
            logger.warning(f"Could not find text span for finding {finding_id}")
            continue
        start, end = int(spans[0][0]), int(spans[0][1])

        original_text = None
        message_index = None
        part_index = None

        # Search through messages to find the span
        for i, msg in enumerate(payload.get("messages", [])):
            content = msg.get("content", "")

            if start < len(content) and end <= len(content):
                original_text = content[start:end]
                message_index = i
                part_index = 0  # Simplified - assuming single content per message
                break

        if not original_text:
            logger.warning(f"Could not find text span for finding {finding_id}")
            continue

        # Generate working token
        working_token = f"WORKING_{session_id[:16]}_{uuid.uuid4().hex[:16]}"

        # Store in vault
        await vault_client.store_entity(
            session_id=session_id,
            entity_id=original_text,
            restore_policy="warn",  # Default to warn per A3
        )

        # Store in token map
        token_map[working_token] = original_text

        # Replace in message content
        if message_index is not None and part_index is not None:
            msg = redacted_payload["messages"][message_index]
            content = msg.get("content", "")

            # Replace the span with token
            new_content = content[:start] + working_token + content[end:]
            msg["content"] = new_content

    return redacted_payload, token_map


async def restore_response(
    response: Dict[str, Any],
    token_map: Dict[str, str],
    session_id: str,
) -> Dict[str, Any]:
    """
    Restore original values from working tokens in response (A3).
    Only restores tokens if policy allows (warn/block/pass-with-marker).

    Flow:
    1. Scan response for working tokens
    2. Restore from vault if allowed
    3. Replace tokens with original values
    """
    restored_response = response.copy()

    # Extract content from response
    content = ""
    if "choices" in restored_response and len(restored_response["choices"]) > 0:
        delta = restored_response["choices"][0].get("delta", {})
        content = delta.get("content", "")

    # Find all working tokens in content
    tokens_to_restore = []
    for token in token_map.keys():
        if token in content:
            tokens_to_restore.append(token)

    # Restore tokens from vault (warn policy allows restore)
    for token in tokens_to_restore:
        original_value = await vault_client.restore_entity(
            session_id=session_id,
            working_token=token,
        )
        if original_value:
            content = content.replace(token, original_value)

    # Update response with restored content
    if "choices" in restored_response and len(restored_response["choices"]) > 0:
        restored_response["choices"][0]["delta"]["content"] = content

    return restored_response


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("Gateway starting up...")
    logger.info(f"Detection service URL: {DETECTION_SERVICE_URL}")
    logger.info(f"Fail mode default: {FAIL_MODE_DEFAULT}")
    logger.info(f"High-risk classes: {FAIL_MODE_HIGH_RISK_CLASSES}")
    yield
    logger.info("Gateway shutting down...")


app = FastAPI(
    title="AI Protection Core Gateway",
    description="OpenAI-compatible gateway with inline detection (v1 Core)",
    version="0.0.1",
    lifespan=lifespan,
)


class ChatCompletionRequest(BaseModel):
    model: str
    messages: list
    stream: bool = False
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list
    usage: dict


def create_event(
    event_type: str,
    severity: str,
    actor: dict,
    payload: Optional[dict] = None,
    request_id: Optional[str] = None,
    session_id: Optional[str] = None,
    decision_id: Optional[str] = None,
    policy_id: Optional[str] = None,
    policy_version: Optional[int] = None,
) -> Event:
    """Create an audit event (no raw text per A5)."""
    global event_counter
    event_counter += 1

    event = Event(
        event_id=f"evt_{uuid.uuid4().hex[:24]}",
        schema_version="0.0.1",
        type=event_type,
        severity=severity,
        occurred_at=datetime.utcnow().isoformat(),
        tenant_id="ten_default",
        actor=actor,
        raw_text="none",
        request_id=request_id,
        session_id=session_id,
        decision_id=decision_id,
        policy_id=policy_id,
        policy_version=policy_version,
        payload=payload or {},
    )
    return event


async def log_event(event: Event):
    """Emit event to PostgreSQL event sink."""
    await event_sink.emit_event(event)


async def detect_t1(text: str, request_id: str, session_id: str) -> list[Finding]:
    """Run T1 detection on text."""
    start_time = time.time()

    try:
        # Detect text length to choose latency budget
        text_bytes = len(text.encode("utf-8"))
        if text_bytes <= 1024:
            budget_ms = LATENCY_BUDGET_MS_1KB
        else:
            budget_ms = LATENCY_BUDGET_MS_10KB

        # Call detection service
        result = await detection_client.detect_t1(
            session_id=session_id,
            text=text,
            request_id=request_id,
            latency_budget_ms=budget_ms,
        )

        latency_ms = (time.time() - start_time) * 1000

        # Log event
        await log_event(
            create_event(
                event_type="detector_unavailable",
                severity="warn",
                actor={"kind": "system", "id": "gateway"},
                payload={
                    "detector": "t1",
                    "error_code": result.get("error_code", "UNKNOWN"),
                    "error_message": result.get("error_message", ""),
                    "latency_ms": latency_ms,
                },
                request_id=request_id,
                session_id=session_id,
            )
        )

        return result.get("findings", [])

    except Exception as e:
        latency_ms = (time.time() - start_time) * 1000
        logger.error(f"T1 detection error: {e}")

        # Emit detector unavailable event
        await log_event(
            create_event(
                event_type="detector_unavailable",
                severity="warn",
                actor={"kind": "system", "id": "gateway"},
                payload={
                    "detector": "t1",
                    "error_code": "TIMEOUT",
                    "error_message": str(e),
                    "latency_ms": latency_ms,
                },
                request_id=request_id,
                session_id=session_id,
            )
        )

        # T1 detection failure is not fatal (fail-mode default)
        return []


async def apply_fail_mode(findings: list[Finding]) -> tuple[str, str]:
    """Apply fail-mode per A4."""
    high_risk_classes = FAIL_MODE_HIGH_RISK_CLASSES
    default_mode = FAIL_MODE_DEFAULT

    # Check if any high-risk class is found (findings are contract dicts)
    def _data_class(f):
        if isinstance(f, dict):
            return f.get("data_class", "")
        return getattr(f, "data_class", "")

    has_high_risk = any(_data_class(f) in high_risk_classes for f in findings)

    if has_high_risk:
        return "block", "block_high_risk_report_low_risk"
    else:
        return "warn", "block_high_risk_report_low_risk"


async def get_session_history(session_id: str, last_n: int = 5) -> List[Dict[str, str]]:
    """
    Get session history from vault (D1 - Context-Aware T2).

    Returns list of message dicts with role and content.
    """
    try:
        # Get all tokens for this session
        tokens = await vault_client.get_session_entries(session_id)

        if not tokens:
            return []

        # In a real implementation, we'd fetch the original messages from the vault
        # For now, return empty history (T2 will work on current message only)
        # This is a placeholder - vault should store the actual message history
        return []

    except Exception as e:
        logger.error(f"Error fetching session history: {e}")
        return []


@app.get("/health")
async def health_check():
    """Health check endpoint (B5)."""
    return {"status": "healthy"}


@app.get("/ready")
async def ready_check():
    """Readiness check endpoint (B5)."""
    # Check if detection service is available
    try:
        await detection_client.health_check()
        return {"status": "ready"}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"detection service unavailable: {e}",
        )


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest, req: Request):
    """
    OpenAI-compatible chat completions endpoint (streaming and non-streaming).
    Implements the detection pipeline per A2, A3, A4, D1, C1, C2.

    Fourth Executable Slice: Context-aware T2, Vault integration, feedback loop.
    """
    # Check kill switch first (C5)
    if POLICY.check_kill_switch():
        logger.warning(f"Kill switch is active - blocking all requests")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kill switch active - all requests blocked",
        )

    # Extract API key from request headers
    api_key = req.headers.get("Authorization", "").replace("Bearer ", "")
    if api_key not in API_KEYS.values():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    # Find API key ID
    api_key_id = next((k for k, v in API_KEYS.items() if v == api_key), "key_unknown")

    # Generate request ID
    import uuid

    request_id = f"req_{uuid.uuid4().hex[:26]}"

    # Create session ID
    session_id = f"ses_{uuid.uuid4().hex[:26]}"

    # Extract messages text for T1 detection
    messages_text = "\n".join([msg.get("content", "") for msg in request.messages])

    # Log incoming request
    await log_event(
        create_event(
            event_type="request_completed",
            severity="info",
            actor={"kind": "api_key", "id": api_key_id},
            payload={
                "model": request.model,
                "message_count": len(request.messages),
                "stream": request.stream,
            },
            request_id=request_id,
            session_id=session_id,
        )
    )

    # T1 detection on incoming message
    t1_findings = await detect_t1(messages_text, request_id, session_id)

    # T2 detection with session history (D1 - Context-Aware)
    t2_findings = []
    try:
        # Fetch session history from vault (last N turns)
        history = await get_session_history(session_id, last_n=5)

        # Call detection service for T2
        t2_result = await detection_client.detect_t2(
            session_id=session_id,
            text=messages_text,
            request_id=request_id,
            latency_budget_ms=LATENCY_BUDGET_MS_10KB,  # T2 budget
            history=history,
        )

        t2_findings = t2_result.get("findings", [])
    except Exception as e:
        logger.error(f"T2 detection error: {e}")
        # T2 failure is not fatal (fail-mode default per A4)

    # E5 - Local LLM Judge: resolve grey-zone confidence findings
    try:
        grey_zone = [
            f
            for f in t2_findings
            if isinstance(f, dict)
            and JUDGE_GREY_ZONE_LOW <= float(f.get("confidence", 0.0)) < JUDGE_GREY_ZONE_HIGH
        ]
        for gzf in grey_zone:
            verdict = await judge_client.judge(
                request_id=request_id,
                text=messages_text,
                session_id=session_id,
                context=history,
                candidate_class=gzf.get("data_class"),
            )
            if verdict:
                # Judge refines confidence and class; mark validated
                gzf["confidence"] = float(verdict.get("confidence", gzf.get("confidence", 0.5)))
                gzf["data_class"] = verdict.get("data_class", gzf.get("data_class", "unknown"))
                if not verdict.get("is_sensitive", False):
                    gzf["data_class"] = "benign"
                    gzf["confidence"] = 0.0
                gzf["validated"] = True
                gzf["ext"] = dict(
                    gzf.get("ext") or {}, judge_reasoning=verdict.get("reasoning", "")
                )
        # Drop benign-ized grey-zone findings
        t2_findings = [
            f for f in t2_findings if not (isinstance(f, dict) and f.get("data_class") == "benign")
        ]
    except Exception as e:
        logger.warning(f"Judge grey-zone resolution error (fail-open): {e}")

    # Combine findings from T1 and T2
    all_findings = t1_findings + t2_findings

    # Apply fail-mode
    action, fail_mode = await apply_fail_mode(all_findings)

    # Calculate latency
    latency_ms = 0

    # Create decision event
    decision_event = create_event(
        event_type="request_completed",
        severity="info",
        actor={"kind": "api_key", "id": api_key_id},
        payload={
            "action": action,
            "fail_mode": fail_mode,
            "finding_count": len(all_findings),
            "t1_findings": len(t1_findings),
            "t2_findings": len(t2_findings),
            "latency_ms": latency_ms,
        },
        request_id=request_id,
        session_id=session_id,
    )
    await log_event(decision_event)

    # Persist decision and findings
    await event_sink.emit_decision(
        decision_id=f"dec_{request_id}",
        event_id=decision_event.event_id,
        session_id=session_id,
        action=action,
        fail_mode_used=fail_mode,
        policy_version=1,
        latency_ms=latency_ms,
        findings=all_findings,
    )

    # If action is block, return error
    if action == "block":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"Blocked by fail-mode: {fail_mode}"
        )

    # Forward to upstream adapter based on model
    adapter = UPSTREAM_ADAPTERS.get(request.model)
    if not adapter:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Model {request.model} not supported",
        )

    # Forward request to upstream
    try:
        if request.stream:
            # Streaming response
            async def generate():
                async for chunk in adapter(request, stream=True):
                    if isinstance(chunk, str):
                        # Handle SSE format
                        yield chunk
                    else:
                        # Handle direct response
                        # Convert to SSE format for streaming
                        if "choices" in chunk and len(chunk["choices"]) > 0:
                            delta = chunk["choices"][0].get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                import json

                                sse_chunk = {
                                    "id": chunk.get("id", request_id),
                                    "object": "chat.completion.chunk",
                                    "created": chunk.get("created", int(time.time())),
                                    "model": chunk.get("model", request.model),
                                    "choices": [
                                        {
                                            "index": 0,
                                            "delta": {"content": content},
                                            "finish_reason": None,
                                        }
                                    ],
                                }
                                yield f"data: {json.dumps(sse_chunk)}\n\n"
                                if chunk.get("choices", [{}])[0].get("finish_reason") == "stop":
                                    yield "data: [DONE]\n\n"

            return StreamingResponse(generate(), media_type="text/event-stream")
        else:
            # Non-streaming response
            response = await adapter(request, stream=False)

            if isinstance(response, dict) and "choices" in response:
                # OpenAI/Anthropic response format
                return ChatCompletionResponse(
                    id=response.get("id", request_id),
                    created=response.get("created", int(time.time())),
                    model=response.get("model", request.model),
                    choices=response.get("choices", []),
                    usage=response.get("usage", {}),
                )
            else:
                # Gemini response format
                # Convert to OpenAI-compatible format
                content_text = ""
                if response.candidates:
                    content_text = (
                        response.candidates[0]
                        .get("content", {})
                        .get("parts", [{}])[0]
                        .get("text", "")
                    )

                return ChatCompletionResponse(
                    id=request_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content_text},
                            "finish_reason": "stop",
                        }
                    ],
                    usage={
                        "prompt_tokens": len(messages_text),
                        "completion_tokens": len(content_text),
                        "total_tokens": len(messages_text) + len(content_text),
                    },
                )

    except Exception as e:
        logger.error(f"Upstream adapter error: {e}")
        # Fallback: echo response (for testing)
        response_text = f"AI Protection Core: upstream error: {e}"

    if request.stream:
        # Streaming response
        async def generate() -> AsyncGenerator[str, None]:
            chunk1 = {
                "id": request_id,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": request.model,
                "choices": [
                    {"index": 0, "delta": {"content": response_text}, "finish_reason": None}
                ],
            }
            chunk2 = {
                "id": request_id,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": request.model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
            yield f"data: {json.dumps(chunk1)}\n\n"
            yield f"data: {json.dumps(chunk2)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")
    else:
        # Non-streaming response
        return ChatCompletionResponse(
            id=request_id,
            created=int(time.time()),
            model=request.model,
            choices=[
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": response_text},
                    "finish_reason": "stop",
                }
            ],
            usage={
                "prompt_tokens": len(messages_text),
                "completion_tokens": len(response_text),
                "total_tokens": len(messages_text) + len(response_text),
            },
        )


# UI Routes
@app.get("/")
async def dashboard(request: Request):
    """Redirect to detections page."""
    return templates.TemplateResponse("detections.html", {"request": request})


@app.get("/detections")
async def list_detections(request: Request):
    """List recent detections from PostgreSQL."""
    decisions = await event_sink.get_recent_decisions(limit=100)
    return templates.TemplateResponse(
        "detections.html",
        {
            "request": request,
            "decisions": decisions,
        },
    )


@app.get("/detections/{decision_id}/details")
async def decision_details(request: Request, decision_id: str):
    """Show details for a specific decision."""
    decision = await event_sink.get_recent_decisions(limit=1)
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found")

    findings = await event_sink.get_findings_by_decision(decision_id)

    return templates.TemplateResponse(
        "detections.html",
        {
            "request": request,
            "decision": decision[0],
            "findings": findings,
            "show_details": True,
        },
    )


@app.get("/switches")
async def policy_switches(request: Request):
    """Show policy switches and kill switch status."""
    # Mock kill switch status (would come from Policy/Vault in real implementation)
    kill_switch_active = False
    fail_mode = "block_high_risk_report_low_risk"
    high_risk_classes = ["credentials", "trade_secrets", "export_controlled"]

    return templates.TemplateResponse(
        "switches.html",
        {
            "request": request,
            "kill_switch_active": kill_switch_active,
            "fail_mode": fail_mode,
            "high_risk_classes": high_risk_classes,
        },
    )


@app.post("/switches/kill")
async def toggle_kill_switch(request: Request):
    """Toggle the kill switch."""
    # Mock implementation - would update Policy/Vault in real implementation
    kill_switch_active = not kill_switch_active

    # In real implementation, this would:
    # 1. Sign the update (C5)
    # 2. Store in Policy/Vault
    # 3. Update kill_switch flag

    return templates.TemplateResponse(
        "switches.html",
        {
            "request": request,
            "kill_switch_active": kill_switch_active,
            "fail_mode": "block_high_risk_report_low_risk",
            "high_risk_classes": ["credentials", "trade_secrets", "export_controlled"],
        },
    )


@app.get("/overrides")
async def override_queue(request: Request):
    """Show override queue."""
    return templates.TemplateResponse("overrides.html", {"request": request})


# Feedback Loop Routes (C1 - Feedback Loop & Corpus Tuning)
@app.get("/feedback")
async def feedback_list(request: Request):
    """List feedback entries (both submitted and pending review)."""
    import os
    from datetime import datetime

    feedback_dir = "feedback"
    feedback_entries = []

    if os.path.exists(feedback_dir):
        for filename in sorted(os.listdir(feedback_dir), reverse=True):
            if filename.endswith(".json"):
                filepath = os.path.join(feedback_dir, filename)
                try:
                    with open(filepath, "r") as f:
                        data = json.load(f)
                        feedback_entries.append(
                            {
                                "id": filename.replace(".json", ""),
                                "timestamp": data.get("timestamp"),
                                "request_id": data.get("request_id"),
                                "session_id": data.get("session_id"),
                                "finding": data.get("finding", {}),
                                "feedback": data.get("feedback", "false_positive"),
                                "confidence": data.get("confidence", "low"),
                                "reviewed": data.get("reviewed", False),
                            }
                        )
                except Exception as e:
                    logger.error(f"Error loading feedback {filename}: {e}")

    return templates.TemplateResponse(
        "feedback.html",
        {
            "request": request,
            "feedback_entries": feedback_entries,
        },
    )


@app.post("/feedback/{feedback_id}/submit")
async def submit_feedback(
    request: Request,
    feedback_id: str,
    feedback: str = "false_positive",
    confidence: str = "low",
):
    """
    Submit feedback for a detection (C1).
    Feedback is saved to feedback/ directory for later review.
    """
    import os
    from datetime import datetime
    import uuid

    # Generate feedback ID if not provided
    if not feedback_id:
        feedback_id = f"fb_{uuid.uuid4().hex[:16]}"

    # Get request details from session
    request_id = request.headers.get("X-Request-ID", "unknown")
    session_id = request.headers.get("X-Session-ID", "unknown")

    # Get the original finding from the request body
    finding = None
    try:
        form_data = await request.form()
        finding = {
            "data_class": form_data.get("data_class", "unknown"),
            "detector": form_data.get("detector", "unknown"),
            "detector_version": form_data.get("detector_version", "unknown"),
            "reason": form_data.get("reason", ""),
            "confidence": form_data.get("confidence", "low"),
        }
    except Exception as e:
        logger.error(f"Error parsing finding data: {e}")

    # Create feedback entry
    feedback_entry = {
        "id": feedback_id,
        "timestamp": datetime.utcnow().isoformat(),
        "request_id": request_id,
        "session_id": session_id,
        "finding": finding,
        "feedback": feedback,
        "confidence": confidence,
        "reviewed": False,
    }

    # Save to feedback directory
    feedback_dir = "feedback"
    os.makedirs(feedback_dir, exist_ok=True)
    feedback_file = os.path.join(feedback_dir, f"{feedback_id}.json")

    with open(feedback_file, "w") as f:
        json.dump(feedback_entry, f, indent=2)

    logger.info(f"Feedback submitted: {feedback_id} - {feedback} (confidence: {confidence})")

    return templates.TemplateResponse(
        "feedback.html",
        {
            "request": request,
            "feedback_id": feedback_id,
            "feedback": feedback,
            "confidence": confidence,
            "success": True,
        },
    )


@app.get("/health")
async def health_check():
    """Health check endpoint (B5)."""
    return {"status": "healthy"}


@app.get("/ready")
async def ready_check():
    """Readiness check endpoint (B5)."""
    # Check if detection service is available
    try:
        await detection_client.health_check()
        return {"status": "ready"}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"detection service unavailable: {e}",
        )


# Analytics Routes (B5)
from gateway.routes_analytics import get_aggregator


@app.get("/analytics")
async def analytics_dashboard(request: Request):
    """Analytics dashboard (B5)."""
    return templates.TemplateResponse("analytics.html", {"request": request})


@app.get("/analytics/detections-over-time")
async def get_detections_over_time(days: int = 7):
    """Get detections over time (B5)."""
    try:
        aggregator = get_aggregator()
        data = aggregator.get_detections_over_time(period="hourly", days=days)
        return data
    except Exception as e:
        logger.error(f"Error getting detections over time: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/analytics/top-data-classes")
async def get_top_data_classes(limit: int = 10):
    """Get top data classes (B5)."""
    try:
        aggregator = get_aggregator()
        data = aggregator.get_top_data_classes(limit=limit)
        return data
    except Exception as e:
        logger.error(f"Error getting top data classes: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/analytics/false-positive-rate")
async def get_false_positive_rate(days: int = 7):
    """Get false positive rate (B5)."""
    try:
        aggregator = get_aggregator()
        data = aggregator.get_false_positive_rate(days=days)
        return data
    except Exception as e:
        logger.error(f"Error getting false positive rate: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/analytics/user-key-breakdown")
async def get_user_key_breakdown(days: int = 7):
    """Get user/key breakdown (B5)."""
    try:
        aggregator = get_aggregator()
        data = aggregator.get_user_key_breakdown(days=days)
        return data
    except Exception as e:
        logger.error(f"Error getting user/key breakdown: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/analytics/detection-trend")
async def get_detection_trend(days: int = 30):
    """Get detection trend (B5)."""
    try:
        aggregator = get_aggregator()
        data = aggregator.get_detection_trend(days=days)
        return data
    except Exception as e:
        logger.error(f"Error getting detection trend: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


# Analyst Copilot routes (B5, Slice 6)
from gateway.routes_copilot import router as copilot_router

app.include_router(copilot_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=GATEWAY_PORT)
