#!/usr/bin/env python3
"""
Detection Client - gRPC client for gateway to communicate with detection service.
"""

import asyncio
import logging
import time
from typing import Optional, Dict, Any

from contracts.v0.detect_pb2 import DetectRequest, DetectResponse
from contracts.v0.detect_pb2_grpc import DetectionServiceStub
from contracts.v0.finding import Finding

logger = logging.getLogger(__name__)

class DetectionClient:
    """gRPC client for detection service."""

    def __init__(self, service_url: str):
        self.service_url = service_url
        self.channel = None
        self.stub = None

    async def connect(self):
        """Connect to detection service."""
        logger.info(f"Connecting to detection service at {self.service_url}")
        self.channel = grpc.aio.insecure_channel(self.service_url)
        self.stub = DetectionServiceStub(self.channel)

    async def disconnect(self):
        """Disconnect from detection service."""
        if self.channel:
            await self.channel.close()

    async def health_check(self) -> bool:
        """Check if detection service is healthy."""
        try:
            # Create empty request for health check
            request = DetectRequest(
                request_id="health_check",
                tenant_id="ten_default",
                direction="request",
                deadline_ms=1000,
                policy={"policy_id": "pol_default", "policy_version": 1},
                parts=[
                    TextPart(
                        message_index=0,
                        part_index=0,
                        role="system",
                        content_type="text",
                        content="health check",
                    )
                ],
            )

            # Call Detect with short timeout
            response = await asyncio.wait_for(
                self.stub.Detect(request),
                timeout=1.0,
            )

            logger.info(f"Health check successful: {len(response.findings)} findings")
            return True

        except asyncio.TimeoutError:
            logger.error("Health check timeout")
            return False

        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return False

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
        if not self.stub:
            await self.connect()

        start_time = time.time()

        try:
            # Create DetectRequest
            request = DetectRequest(
                request_id=request_id,
                tenant_id="ten_default",
                session_id=session_id,
                direction="request",
                deadline_ms=latency_budget_ms + 100,  # Add 100ms buffer
                policy={"policy_id": "pol_default", "policy_version": 1},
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

            # Call Detect
            response = await asyncio.wait_for(
                self.stub.Detect(request),
                timeout=latency_budget_ms / 1000.0 + 1.0,  # Convert to seconds + buffer
            )

            latency_ms = (time.time() - start_time) * 1000

            logger.info(f"T1 detection: {len(response.findings)} findings in {latency_ms:.2f}ms")

            return {
                "findings": response.findings,
                "latency_ms": latency_ms,
                "detector_status": response.detectors[0] if response.detectors else None,
            }

        except asyncio.TimeoutError:
            latency_ms = (time.time() - start_time) * 1000
            logger.error(f"T1 detection timeout after {latency_ms:.2f}ms (budget: {latency_budget_ms}ms)")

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

        T2 is currently a stub returning not_implemented.
        Per A4, gateway must handle this as fail-mode, not crash.

        Args:
            session_id: Session identifier
            text: Text to detect
            request_id: Request identifier
            latency_budget_ms: Latency budget in milliseconds
            history: Previous messages for context-aware detection

        Returns:
            Dict with findings (empty for stub) and optional error info
        """
        # T2 stub returns no findings (not_implemented)
        # Gateway will handle this as fail-mode per A4
        return {
            "findings": [],
            "latency_ms": 0,
            "error_code": "NOT_IMPLEMENTED",
            "error_message": "T2 detection not implemented in v1",
        }
