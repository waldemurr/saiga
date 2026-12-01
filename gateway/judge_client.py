"""
Judge Client - gateway-side client for the Local LLM Judge (E5).

Used only for grey-zone findings (confidence between the auto-block and
auto-allow thresholds). Any failure degrades gracefully (fail-open) so
the judge never blocks the request path harder than T2 already does.
"""

import logging
import time
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)


class JudgeClient:
    """HTTP client for the judge service."""

    def __init__(self, service_url: str, timeout_s: float = 8.0):
        self.service_url = service_url.rstrip("/")
        self.timeout_s = timeout_s
        self.client: Optional[httpx.AsyncClient] = None

    async def connect(self):
        if self.client is None:
            self.client = httpx.AsyncClient(
                base_url=self.service_url, timeout=self.timeout_s
            )

    async def close(self):
        if self.client:
            await self.client.aclose()
            self.client = None

    async def health_check(self) -> bool:
        try:
            await self.connect()
            response = await self.client.get("/health", timeout=5.0)
            return response.status_code == 200
        except Exception:
            return False

    async def judge(
        self,
        request_id: str,
        text: str,
        session_id: Optional[str] = None,
        context: Optional[List[Dict[str, str]]] = None,
        candidate_class: Optional[str] = None,
        deadline_ms: int = 8000,
    ) -> Optional[Dict[str, Any]]:
        """
        Judge one excerpt. Returns verdict dict or None on failure.

        Verdict: {is_sensitive, data_class, confidence, reasoning, latency_ms}
        """
        start = time.time()
        try:
            await self.connect()
            response = await self.client.post(
                "/judge",
                json={
                    "request_id": request_id,
                    "text": text,
                    "session_id": session_id,
                    "context": context or [],
                    "candidate_class": candidate_class,
                    "deadline_ms": deadline_ms,
                },
                timeout=deadline_ms / 1000.0 + 1.0,
            )
            response.raise_for_status()
            verdict = response.json()
            logger.info(
                f"Judge {request_id}: {verdict.get('data_class')} "
                f"conf={verdict.get('confidence')} in {(time.time()-start)*1000:.0f}ms"
            )
            return verdict
        except Exception as e:
            logger.warning(f"Judge call failed (fail-open): {e}")
            return None
