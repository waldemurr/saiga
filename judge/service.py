"""
Judge Service (E5) - local LLM judge for grey-zone findings.

Runs as a small FastAPI service in front of the llama.cpp-compatible
endpoint (Qwen3.8-27B or Phi-3-mini). The gateway calls it only for
findings whose confidence falls into the grey zone, so latency stays
within the T2 budget.
"""

import logging
import os
import time
from typing import Any, Optional

import httpx
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel

from judge.prompt_engineer import PromptEngineer

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

JUDGE_LLM_URL = os.getenv("JUDGE_LLM_URL", "http://localhost:8006")
JUDGE_LLM_MODEL = os.getenv("JUDGE_LLM_MODEL", "Qwen3.8-27B")
JUDGE_TIMEOUT_S = float(os.getenv("JUDGE_TIMEOUT_S", "8"))
JUDGE_PORT = int(os.getenv("JUDGE_PORT", "8007"))
JUDGE_MAX_TOKENS = int(os.getenv("JUDGE_MAX_TOKENS", "150"))

app = FastAPI(title="SAIGA Judge Service (E5)")
prompt_engineer = PromptEngineer()


class JudgeRequest(BaseModel):
    """Request to judge a text excerpt."""

    request_id: str
    text: str
    session_id: Optional[str] = None
    context: Optional[list[dict]] = None  # [{role, content}, ...]
    candidate_class: Optional[str] = None  # detector's tentative data_class
    deadline_ms: int = 8000


class JudgeVerdict(BaseModel):
    """Judge verdict on one excerpt."""

    request_id: str
    is_sensitive: bool
    data_class: str
    confidence: float
    reasoning: str
    latency_ms: float
    judge_version: str = "e5-1.0.0"


async def _call_llm(messages: list[dict], timeout_s: float) -> str:
    """Call the llama.cpp-compatible chat completions endpoint."""
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        response = await client.post(
            f"{JUDGE_LLM_URL}/v1/chat/completions",
            json={
                "model": JUDGE_LLM_MODEL,
                "messages": messages,
                "max_tokens": JUDGE_MAX_TOKENS,
                "temperature": 0.1,  # deterministic verdicts
            },
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]


@app.get("/health")
async def health():
    """Check judge service and LLM endpoint availability."""
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(f"{JUDGE_LLM_URL}/v1/models")
        llm_ok = response.status_code == 200
    except Exception as e:
        logger.warning(f"Judge LLM endpoint unreachable: {e}")
        llm_ok = False

    if not llm_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Judge LLM endpoint unavailable",
        )
    return {"status": "healthy", "llm_model": JUDGE_LLM_MODEL}


@app.post("/judge", response_model=JudgeVerdict)
async def judge(request: JudgeRequest) -> JudgeVerdict:
    """Judge one text excerpt for sensitive content."""
    start = time.time()
    timeout_s = min(JUDGE_TIMEOUT_S, request.deadline_ms / 1000.0)

    messages = prompt_engineer.build_messages(
        text=request.text,
        context=request.context,
        candidate_class=request.candidate_class,
    )

    try:
        raw = await _call_llm(messages, timeout_s=timeout_s)
    except Exception as e:
        logger.error(f"Judge LLM call failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Judge LLM call failed: {e}",
        )

    verdict = prompt_engineer.parse_verdict(raw)
    latency_ms = (time.time() - start) * 1000

    logger.info(
        f"Judge verdict for {request.request_id}: class={verdict['data_class']} "
        f"sensitive={verdict['is_sensitive']} conf={verdict['confidence']:.2f} "
        f"in {latency_ms:.0f}ms"
    )

    return JudgeVerdict(
        request_id=request.request_id,
        is_sensitive=verdict["is_sensitive"],
        data_class=verdict["data_class"],
        confidence=verdict["confidence"],
        reasoning=verdict["reasoning"],
        latency_ms=latency_ms,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=JUDGE_PORT)
