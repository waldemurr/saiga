#!/usr/bin/env python3
"""
Detection Client - HTTP client for gateway to communicate with detection service.
Transport is JSON over HTTP (contract boundary defined by contracts.types).
"""

import logging
import time
from typing import Any, Dict, List, Optional

import httpx

from contracts.types import DetectRequest, TextPart

logger = logging.getLogger(__name__)


class DetectionClient:
    """HTTP client for the detection service."""

    def __init__(self, service_url: str):
        self.service_url = service_url.rstrip("/")
        self.client: Optional[httpx.AsyncClient] = None

    async def connect(self):
        """Connect to detection service."""
        logger.info(f"Connecting to detection service at {self.service_url}")
        if self.client is None:
            self.client = httpx.AsyncClient(base_url=self.service_url, timeout=10.0)

    async def disconnect(self):
        """Disconnect from detection service."""
        if self.client:
            await self.client.aclose()
            self.client = None

    async def health_check(self) -> bool:
        """Check if detection service is healthy."""
        try:
            await self.connect()
            response = await self.client.get("/health", timeout=2.0)
            healthy = response.status_code == 200
            if healthy:
                logger.info("Detection health check successful")
            else:
                logger.error(f"Detection health check returned {response.status_code}")
            return healthy
        except Exception as e:
            logger.error(f"Detection health check failed: {e}")
            return False

    async def _detect(self, request: DetectRequest, timeout_s: float) -> Dict[str, Any]:
        """Call /detect and return parsed response dict."""
        await self.connect()
        response = await self.client.post(
            "/detect",
            json=request.model_dump(mode="json"),
            timeout=timeout_s,
        )
        response.raise_for_status()
        return response.json()

    async def detect_t1(
        self,
        session_id: str,
        text: str,
        request_id: str,
        latency_budget_ms: int,
    ) -> Dict[str, Any]:
        """
        Run T1 detection on text.

        Args:
            session_id: Session identifier
            text: Text to detect
            request_id: Request identifier
            latency_budget_ms: Latency budget in milliseconds (C2)

        Returns:
            Dict with findings and optional error info
        """
        start_time = time.time()

        try:
            request = DetectRequest(
                request_id=request_id,
                tenant_id="ten_default",
                session_id=session_id,
                direction="incoming",
                deadline_ms=latency_budget_ms + 100,
                policy={"policy_id": "pol_default", "policy_version": 1},
                tiers=["T1"],
                parts=[
                    TextPart(
                        message_index=0,
                        part_index=0,
                        role="user",
                        content_type="text",
                        content=text,
                    )
                ],
            )

            response = await self._detect(
                request,
                timeout_s=latency_budget_ms / 1000.0 + 1.0,
            )

            latency_ms = (time.time() - start_time) * 1000
            findings = response.get("findings", [])

            logger.info(f"T1 detection: {len(findings)} findings in {latency_ms:.2f}ms")

            return {
                "findings": findings,
                "latency_ms": latency_ms,
                "detector_status": (response.get("detectors") or [None])[0],
            }

        except (httpx.TimeoutException, TimeoutError):
            latency_ms = (time.time() - start_time) * 1000
            logger.error(
                f"T1 detection timeout after {latency_ms:.2f}ms (budget: {latency_budget_ms}ms)"
            )

            # Return empty findings - gateway will handle as fail-mode (A4)
            return {
                "findings": [],
                "latency_ms": latency_ms,
                "error_code": "TIMEOUT",
                "error_message": f"Detection timeout after {latency_ms:.2f}ms",
            }

        except Exception as e:
            latency_ms = (time.time() - start_time) * 1000
            logger.error(f"T1 detection error: {e}")

            # Return empty findings - gateway will handle as fail-mode (A4)
            return {
                "findings": [],
                "latency_ms": latency_ms,
                "error_code": "UNAVAILABLE",
                "error_message": str(e),
            }

    async def detect_t2(
        self,
        session_id: str,
        text: str,
        request_id: str,
        latency_budget_ms: int,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Run T2 detection on text with session history (D1 - Context-Aware).

        Per A4, gateway must handle failures as fail-mode, not crash.

        Args:
            session_id: Session identifier
            text: Text to detect
            request_id: Request identifier
            latency_budget_ms: Latency budget in milliseconds
            history: Previous messages for context-aware detection

        Returns:
            Dict with findings and optional error info
        """
        start_time = time.time()

        try:
            parts = [
                TextPart(
                    message_index=0,
                    part_index=0,
                    role="user",
                    content_type="text",
                    content=text,
                )
            ]
            # History is prepended as prior turns (D1 - context-aware detection)
            for i, msg in enumerate(history or []):
                parts.insert(
                    0,
                    TextPart(
                        message_index=-(len(history or []) - i),
                        part_index=0,
                        role=msg.get("role", "user"),
                        content_type="text",
                        content=msg.get("content", ""),
                    ),
                )

            request = DetectRequest(
                request_id=request_id,
                tenant_id="ten_default",
                session_id=session_id,
                direction="incoming",
                deadline_ms=latency_budget_ms + 500,
                policy={"policy_id": "pol_default", "policy_version": 1},
                tiers=["T2"],
                parts=parts,
            )

            response = await self._detect(
                request,
                timeout_s=latency_budget_ms / 1000.0 + 2.0,
            )

            latency_ms = (time.time() - start_time) * 1000
            findings = response.get("findings", [])

            logger.info(f"T2 detection: {len(findings)} findings in {latency_ms:.2f}ms")

            return {
                "findings": findings,
                "latency_ms": latency_ms,
                "detector_status": (response.get("detectors") or [None])[0],
            }

        except (httpx.TimeoutException, TimeoutError):
            latency_ms = (time.time() - start_time) * 1000
            logger.error(f"T2 detection timeout after {latency_ms:.2f}ms")

            return {
                "findings": [],
                "latency_ms": latency_ms,
                "error_code": "TIMEOUT",
                "error_message": f"T2 detection timeout after {latency_ms:.2f}ms",
            }

        except Exception as e:
            latency_ms = (time.time() - start_time) * 1000
            logger.error(f"T2 detection error: {e}")

            return {
                "findings": [],
                "latency_ms": latency_ms,
                "error_code": "UNAVAILABLE",
                "error_message": str(e),
            }
