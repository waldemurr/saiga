#!/usr/bin/env python3
"""
AI Protection Core Gateway - OpenAI-compatible API.
Serves as the single deployment entry point (A2).
"""

import asyncio
import json
import logging
import os
import time
from typing import AsyncGenerator, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status, Response
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
import httpx
from pydantic import BaseModel
from jinja2 import TemplateNotFound

from policy import load_policy
from vault_client import VaultClient
from detection_client import DetectionClient
from contracts.types import Event, Finding
from event_sink import get_event_sink
from upstream.openai_adapter import adapt_chat_completion as adapt_openai
from upstream.anthropic_adapter import adapt_chat_completion as adapt_anthropic
from upstream.gemini_adapter import adapt_chat_completion as adapt_gemini

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Load configuration
GATEWAY_PORT = int(os.getenv("GATEWAY_PORT", 8000))
DETECTION_SERVICE_URL = os.getenv("DETECTION_SERVICE_URL", "http://localhost:50051")
VAULT_TTL_SECONDS = int(os.getenv("VAULT_TTL_SECONDS", 3600))
FAIL_MODE_DEFAULT = os.getenv("FAIL_MODE_DEFAULT", "block_high_risk_report_low_risk")
FAIL_MODE_HIGH_RISK_CLASSES = os.getenv("FAIL_MODE_HIGH_RISK_CLASSES", "credentials,trade_secrets,export_controlled").split(",")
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

# Initialize event sink
event_sink = get_event_sink()

# Initialize templates
templates = Jinja2Templates(directory="gateway/templates")

# Global event counter for event IDs
event_counter = 0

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
    lifespan=lifespan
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
        event_id=f"evt_{event_counter:26}",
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
        text_bytes = len(text.encode('utf-8'))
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
        await log_event(create_event(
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
        ))

        return result.get("findings", [])

    except Exception as e:
        latency_ms = (time.time() - start_time) * 1000
        logger.error(f"T1 detection error: {e}")

        # Emit detector unavailable event
        await log_event(create_event(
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
        ))

        # T1 detection failure is not fatal (fail-mode default)
        return []

async def apply_fail_mode(findings: list[Finding]) -> tuple[str, str]:
    """Apply fail-mode per A4."""
    high_risk_classes = FAIL_MODE_HIGH_RISK_CLASSES
    default_mode = FAIL_MODE_DEFAULT

    # Check if any high-risk class is found
    has_high_risk = any(
        f.data_class in high_risk_classes
        for f in findings
    )

    if has_high_risk:
        return "block", "block_high_risk_report_low_risk"
    else:
        return "warn", "block_high_risk_report_low_risk"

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
            detail=f"detection service unavailable: {e}"
        )

@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest, req: Request):
    """
    OpenAI-compatible chat completions endpoint (streaming and non-streaming).
    Implements the detection pipeline per A2, A3, A4.
    """
    # Check kill switch first (C5)
    if POLICY.check_kill_switch():
        logger.warning(f"Kill switch is active - blocking all requests")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kill switch active - all requests blocked"
        )

    # Extract API key from request headers
    api_key = req.headers.get("Authorization", "").replace("Bearer ", "")
    if api_key not in API_KEYS.values():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key"
        )

    # Find API key ID
    api_key_id = next((k for k, v in API_KEYS.items() if v == api_key), "key_unknown")

    # Generate request ID
    import uuid
    request_id = f"req_{uuid.uuid4().hex[:26]}"

    # Create session ID
    session_id = f"ses_{uuid.uuid4().hex[:26]}"

    # Extract messages text
    messages_text = "\n".join([msg.get("content", "") for msg in request.messages])

    # Log incoming request
    await log_event(create_event(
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
    ))

    # T1 detection on incoming message
    findings = await detect_t1(messages_text, request_id, session_id)

    # Apply fail-mode
    action, fail_mode = await apply_fail_mode(findings)

    # Calculate latency (would be calculated in real implementation)
    latency_ms = 0

    # Create decision event
    await log_event(create_event(
        event_type="request_completed",
        severity="info",
        actor={"kind": "api_key", "id": api_key_id},
        payload={
            "action": action,
            "fail_mode": fail_mode,
            "finding_count": len(findings),
            "latency_ms": latency_ms,
        },
        request_id=request_id,
        session_id=session_id,
    ))

    # Persist decision and findings
    await event_sink.emit_decision(
        decision_id=f"dec_{request_id}",
        event_id=f"evt_{event_counter}",
        session_id=session_id,
        action=action,
        fail_mode_used=fail_mode,
        policy_version=1,
        latency_ms=latency_ms,
        findings=findings,
    )

    # If action is block, return error
    if action == "block":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Blocked by fail-mode: {fail_mode}"
        )

    # Forward to upstream adapter based on model
    adapter = UPSTREAM_ADAPTERS.get(request.model)
    if not adapter:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Model {request.model} not supported"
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
                                    "choices": [{
                                        "index": 0,
                                        "delta": {"content": content},
                                        "finish_reason": None,
                                    }],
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
                    content_text = response.candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")

                return ChatCompletionResponse(
                    id=request_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[{
                        "index": 0,
                        "message": {"role": "assistant", "content": content_text},
                        "finish_reason": "stop",
                    }],
                    usage={"prompt_tokens": len(messages_text), "completion_tokens": len(content_text), "total_tokens": len(messages_text) + len(content_text)},
                )

    except Exception as e:
        logger.error(f"Upstream adapter error: {e}")
        # Fallback: echo response (for testing)
        response_text = f"AI Protection Core: Message detected {len(findings)} finding(s), action: {action} (upstream error: {e})"

    if request.stream:
        # Streaming response
        async def generate() -> AsyncGenerator[str, None]:
            yield f"data: {json.dumps({'id': request_id, 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': request.model, 'choices': [{'index': 0, 'delta': {'content': response_text}, 'finish_reason': None}])}\n\n"
            yield f"data: {json.dumps({'id': request_id, 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': request.model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")
    else:
        # Non-streaming response
        return ChatCompletionResponse(
            id=request_id,
            created=int(time.time()),
            model=request.model,
            choices=[{
                "index": 0,
                "message": {"role": "assistant", "content": response_text},
                "finish_reason": "stop",
            }],
            usage={"prompt_tokens": len(messages_text), "completion_tokens": len(response_text), "total_tokens": len(messages_text) + len(response_text)},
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
    return templates.TemplateResponse("detections.html", {
        "request": request,
        "decisions": decisions,
    })


@app.get("/detections/{decision_id}/details")
async def decision_details(request: Request, decision_id: str):
    """Show details for a specific decision."""
    decision = await event_sink.get_recent_decisions(limit=1)
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found")

    findings = await event_sink.get_findings_by_decision(decision_id)

    return templates.TemplateResponse("detections.html", {
        "request": request,
        "decision": decision[0],
        "findings": findings,
        "show_details": True,
    })


@app.get("/switches")
async def policy_switches(request: Request):
    """Show policy switches and kill switch status."""
    # Mock kill switch status (would come from Policy/Vault in real implementation)
    kill_switch_active = False
    fail_mode = "block_high_risk_report_low_risk"
    high_risk_classes = ["credentials", "trade_secrets", "export_controlled"]

    return templates.TemplateResponse("switches.html", {
        "request": request,
        "kill_switch_active": kill_switch_active,
        "fail_mode": fail_mode,
        "high_risk_classes": high_risk_classes,
    })


@app.post("/switches/kill")
async def toggle_kill_switch(request: Request):
    """Toggle the kill switch."""
    # Mock implementation - would update Policy/Vault in real implementation
    kill_switch_active = not kill_switch_active

    # In real implementation, this would:
    # 1. Sign the update (C5)
    # 2. Store in Policy/Vault
    # 3. Update kill_switch flag

    return templates.TemplateResponse("switches.html", {
        "request": request,
        "kill_switch_active": kill_switch_active,
        "fail_mode": "block_high_risk_report_low_risk",
        "high_risk_classes": ["credentials", "trade_secrets", "export_controlled"],
    })


@app.get("/overrides")
async def override_queue(request: Request):
    """Show override queue."""
    return templates.TemplateResponse("overrides.html", {"request": request})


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
            detail=f"detection service unavailable: {e}"
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=GATEWAY_PORT)
