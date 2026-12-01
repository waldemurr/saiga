#!/usr/bin/env python3
"""
Analyst Copilot Routes (B5, Slice 6).

Natural-language question answering over the SAIGA event/decision store,
powered by the local LLM judge endpoint. The copilot converts analyst
questions into safe, read-only SQL aggregates, executes them, and has the
LLM summarize the result. Raw text is never exposed (A5): all answers
reference counts, classes, and session/request IDs only.
"""

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/copilot", tags=["copilot"])

COPILOT_LLM_URL = os.getenv("COPILOT_LLM_URL", os.getenv("JUDGE_LLM_URL", "http://localhost:8006"))
COPILOT_LLM_MODEL = os.getenv("COPILOT_LLM_MODEL", os.getenv("JUDGE_LLM_MODEL", "Qwen3.8-27B"))
COPILOT_TIMEOUT_S = float(os.getenv("COPILOT_TIMEOUT_S", "20"))

# Read-only aggregate queries the copilot may choose from (no raw text per A5)
SAFE_QUERIES: Dict[str, str] = {
    "decisions_by_hour": """
        SELECT DATE_TRUNC('hour', created_at) AS bucket, COUNT(*) AS cnt, action
        FROM decisions
        WHERE created_at >= NOW() - INTERVAL '24 hours'
        GROUP BY 1, action ORDER BY 1
    """,
    "decisions_by_day": """
        SELECT DATE_TRUNC('day', created_at) AS bucket, COUNT(*) AS cnt, action
        FROM decisions
        WHERE created_at >= NOW() - INTERVAL '14 days'
        GROUP BY 1, action ORDER BY 1
    """,
    "findings_by_class": """
        SELECT data_class, COUNT(*) AS cnt, AVG(confidence) AS avg_confidence,
               MIN(confidence) AS min_confidence, MAX(confidence) AS max_confidence
        FROM findings
        GROUP BY data_class ORDER BY cnt DESC
    """,
    "findings_by_detector": """
        SELECT detector, COUNT(*) AS cnt, AVG(confidence) AS avg_confidence
        FROM findings
        GROUP BY detector ORDER BY cnt DESC
    """,
    "blocked_recent": """
        SELECT d.decision_id, d.session_id, d.action, d.fail_mode_used, d.created_at
        FROM decisions d
        WHERE d.action = 'block'
        ORDER BY d.created_at DESC LIMIT 20
    """,
    "events_by_type": """
        SELECT type, severity, COUNT(*) AS cnt
        FROM events
        WHERE occurred_at >= NOW() - INTERVAL '7 days'
        GROUP BY type, severity ORDER BY cnt DESC LIMIT 20
    """,
    "sessions_summary": """
        SELECT COUNT(DISTINCT session_id) AS sessions, COUNT(*) AS decisions,
               SUM(CASE WHEN action = 'block' THEN 1 ELSE 0 END) AS blocked
        FROM decisions
        WHERE created_at >= NOW() - INTERVAL '7 days'
    """,
}


class CopilotQuestion(BaseModel):
    question: str
    session_scope: Optional[str] = None


class CopilotAnswer(BaseModel):
    question: str
    intent: str
    rows: List[Dict[str, Any]]
    summary: str
    latency_ms: float


def _classify_intent(question: str) -> str:
    """Rule-based intent routing to a safe query (deterministic, no LLM needed)."""
    q = question.lower()
    if any(w in q for w in ("session", "сесси")):
        return "sessions_summary"
    if any(w in q for w in ("hour", "last 24", "today", "час")):
        return "decisions_by_hour"
    if any(w in q for w in ("day", "week", "trend", "over time", "динамик")):
        return "decisions_by_day"
    if any(w in q for w in ("class", "класс", "what data", "leak")):
        return "findings_by_class"
    if any(w in q for w in ("detector", "детектор", "t1", "t2")):
        return "findings_by_detector"
    if any(w in q for w in ("block", "blocked", "блок")):
        return "blocked_recent"
    if any(w in q for w in ("event", "событи", "audit")):
        return "events_by_type"
    if any(w in q for w in ("user", "ключ")):
        return "sessions_summary"
    return "decisions_by_day"


async def _summarize(question: str, intent: str, rows: List[Dict[str, Any]]) -> str:
    """Ask the local LLM to summarize query results for the analyst."""
    system = (
        "You are a DLP analyst copilot. Summarize the SQL query results answering "
        "the analyst's question in 2-4 sentences. Only reference aggregate numbers, "
        "classes, actions, and IDs - never invent details. If rows are empty, say so."
    )
    user = (
        f"QUESTION: {question}\n"
        f"QUERY: {intent}\n"
        f"ROWS (JSON): {json.dumps(rows[:50], default=str, ensure_ascii=False)}"
    )
    try:
        async with httpx.AsyncClient(timeout=COPILOT_TIMEOUT_S) as client:
            resp = await client.post(
                f"{COPILOT_LLM_URL}/v1/chat/completions",
                json={
                    "model": COPILOT_LLM_MODEL,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "max_tokens": 300,
                    "temperature": 0.2,
                },
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning(f"Copilot LLM summarize failed: {e}")
        return (
            f"LLM summary unavailable ({e}). Query '{intent}' returned "
            f"{len(rows)} row(s); see raw rows in the response."
        )


@router.get("", response_class=HTMLResponse)
async def copilot_ui(request: Request):
    """Serve the analyst copilot UI."""
    from fastapi.templating import Jinja2Templates

    templates = Jinja2Templates(directory="gateway/templates")
    return templates.TemplateResponse(
        request=request,
        name="copilot.html",
        context={"llm_model": COPILOT_LLM_MODEL},
    )


@router.get("/api/queries")
async def list_queries():
    """List the safe queries the copilot can run."""
    return {"queries": sorted(SAFE_QUERIES.keys())}


@router.post("/api/ask", response_model=CopilotAnswer)
async def ask(question: CopilotQuestion) -> CopilotAnswer:
    """Answer an analyst question with a safe aggregate + LLM summary."""
    start = time.time()

    intent = _classify_intent(question.question)
    sql = SAFE_QUERIES.get(intent)
    if not sql:
        raise HTTPException(status_code=400, detail=f"Unknown intent: {intent}")

    rows: List[Dict[str, Any]] = []
    try:
        from gateway.routes_analytics import get_aggregator

        aggregator = get_aggregator()
        with aggregator.Session() as session:
            from sqlalchemy import text

            result = session.execute(text(sql))
            rows = [dict(r._mapping) for r in result.fetchall()]
    except Exception as e:
        logger.warning(f"Copilot query '{intent}' failed: {e}")
        rows = []

    summary = await _summarize(question.question, intent, rows)
    latency_ms = (time.time() - start) * 1000

    return CopilotAnswer(
        question=question.question,
        intent=intent,
        rows=rows,
        summary=summary,
        latency_ms=latency_ms,
    )
