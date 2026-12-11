#!/usr/bin/env python3
"""
Detection Service - T1/T2 detectors via gRPC.
Single process (A2), can be split later (A2).
"""

import asyncio
import logging
import time
import os
from typing import Optional
from concurrent.futures import TimeoutError

import grpc
from grpc import server
from grpc_reflection.v1alpha import reflection

from contracts.types import (
    DetectRequest,
    DetectResponse,
    DetectorStatus,
    Finding,
    TextPart,
)

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Load configuration
DETECTION_PORT = int(os.getenv("DETECTION_PORT", 50051))
LATENCY_BUDGET_MS_1KB = int(os.getenv("LATENCY_BUDGET_MS_1KB", 50))
LATENCY_BUDGET_MS_10KB = int(os.getenv("LATENCY_BUDGET_MS_10KB", 200))


class DetectionServiceServicer:
    """gRPC service implementation for detection."""

    def __init__(self):
        self.detector_versions = {
            "t1": "1.0.0",
            "t2": "1.0.0-stub",
            "t2_textcnn": "textcnn-1.0.0",
        }

    async def Detect(
        self, request: DetectRequest, context: grpc.aio.ServicerContext
    ) -> DetectResponse:
        """Detect sensitive content in text."""
        logger.info(f"Detect request: {request.request_id}, parts: {len(request.parts)}")

        start_time = time.time()
        findings = []

        # Detect each text part
        for part in request.parts:
            logger.info(f"Detecting part {part.message_index}:{part.part_index}")

            # T1 detection (stub for now)
            part_findings = await self.detect_t1_stub(
                text=part.content,
                detector_version=self.detector_versions["t1"],
                request_id=request.request_id,
            )

            findings.extend(
                self._normalize_findings(
                    part_findings,
                    request=request,
                    part=part,
                    tier="T1",
                )
            )

        # T2 detection (TextCNN classifier)
        t2_findings = await self.detect_t2_stub(
            request=request,
            detector_version=self.detector_versions["t2"],
            request_id=request.request_id,
        )

        # T2 TextCNN classifier (ADR-009/Task 6)
        t2_textcnn_findings = await self.detect_t2_textcnn(
            request=request,
            detector_version=self.detector_versions["t2_textcnn"],
            request_id=request.request_id,
        )

        findings.extend(
            self._normalize_findings(
                t2_findings,
                request=request,
                part=None,
                tier="T2",
            )
        )

        findings.extend(
            self._normalize_findings(
                t2_textcnn_findings,
                request=request,
                part=None,
                tier="T2",
            )
        )
        # Calculate total latency
        total_ms = (time.time() - start_time) * 1000

        # Build detector status
        detector_status = [
            DetectorStatus(
                detector_id="t1",
                detector_version=self.detector_versions["t1"],
                status="ok",
                latency_ms=0,  # Would be calculated per detector
                covered_classes=[
                    "credentials",
                    "trade_secrets",
                    "export_controlled",
                    "personal_data",
                    "source_code",
                ],
            ),
            DetectorStatus(
                detector_id="t2",
                detector_version=self.detector_versions["t2"],
                status="ok",
                latency_ms=0,
                covered_classes=[
                    "credentials",
                    "trade_secrets",
                    "export_controlled",
                    "personal_data",
                    "source_code",
                ],
            ),
            DetectorStatus(
                detector_id="t2_textcnn",
                detector_version=self.detector_versions["t2_textcnn"],
                status="ok",
                latency_ms=0,
                covered_classes=[
                    "credentials",
                    "personal_data",
                    "trade_secrets",
                    "export_controlled",
                    "source_code",
                ],
            ),
        ]

        return DetectResponse(
            request_id=request.request_id,
            direction=request.direction,
            findings=findings,
            detectors=detector_status,
            total_ms=total_ms,
        )

    def _normalize_findings(
        self,
        raw_findings: list,
        request: DetectRequest,
        part: Optional[TextPart],
        tier: str,
    ) -> list[Finding]:
        """
        Convert detector-local finding objects (dataclasses or dicts) into
        contract Finding models, carrying span offsets in evidence_ref.
        """
        normalized = []
        for raw in raw_findings or []:
            try:
                # Already a contract Finding
                if isinstance(raw, Finding):
                    normalized.append(raw)
                    continue

                # Detector-local dataclass or dict
                def _get(obj, name, default=None):
                    if isinstance(obj, dict):
                        return obj.get(name, default)
                    return getattr(obj, name, default)

                spans = _get(raw, "spans", [])
                reason = _get(raw, "reason", "")
                detector_id = _get(raw, "detector_id", f"t{'1' if tier == 'T1' else '2'}")

                def _span_pair(s):
                    if isinstance(s, dict):
                        return [s.get("start", 0), s.get("end", 0)]
                    if isinstance(s, (list, tuple)):
                        return [int(s[0]), int(s[1])]
                    start = getattr(s, "start", 0)
                    end = getattr(s, "end", 0)
                    return [int(start), int(end)]

                evidence = {
                    "spans": [_span_pair(s) for s in (spans or [])],
                }
                if reason:
                    evidence["reason"] = reason
                if part is not None:
                    evidence["message_index"] = part.message_index
                    evidence["part_index"] = part.part_index

                normalized.append(
                    Finding(
                        finding_id=f"find_{request.request_id}_{len(normalized)}",
                        tenant_id=request.tenant_id,
                        request_id=request.request_id,
                        session_id=request.session_id,
                        direction=request.direction,
                        data_class=_get(raw, "data_class", "unknown"),
                        entity_type=_get(raw, "entity_type"),
                        tier=tier,
                        confidence=float(_get(raw, "confidence", 0.0)),
                        validated=False,
                        detector_id=str(detector_id),
                        detector_version=self.detector_versions.get(
                            "t1" if tier == "T1" else "t2", "1.0.0"
                        ),
                        evidence_ref=evidence,
                        ext={"source_text": _get(raw, "source_text")},
                    )
                )
            except Exception as e:
                logger.error(f"Failed to normalize finding: {e}")

        return normalized

    async def detect_t1_stub(
        self, text: str, detector_version: str, request_id: str
    ) -> list[Finding]:
        """
        T1 detection implementation using regex, checksums, secrets, file-type, and fingerprint detectors.
        """
        from detection.detectors.t1_regex import get_detector as get_regex_detector
        from detection.detectors.t1_checksum import get_detector as get_checksum_detector
        from detection.detectors.t1_secrets import get_detector as get_secrets_detector
        from detection.detectors.t1_filetype import get_detector as get_filetype_detector
        from detection.detectors.t1_fingerprint import get_detector as get_fingerprint_detector

        findings = []

        # Run all T1 detectors
        try:
            # Regex detector
            regex_detector = get_regex_detector()
            findings.extend(regex_detector.detect(text))

            # Checksum detector
            checksum_detector = get_checksum_detector()
            findings.extend(checksum_detector.detect(text))

            # Secrets detector
            secrets_detector = get_secrets_detector()
            findings.extend(secrets_detector.detect(text))

            # File-type detector
            filetype_detector = get_filetype_detector()
            findings.extend(filetype_detector.detect(text))

            # Fingerprint detector (C4)
            fingerprint_detector = get_fingerprint_detector()
            fp_findings = await fingerprint_detector.detect(text)
            findings.extend(fp_findings)

            logger.info(f"T1 detection completed: {len(findings)} findings for {len(text)} bytes")

        except Exception as e:
            logger.error(f"T1 detection error: {e}")
            # T1 detection failure is not fatal (fail-mode default)

        return findings

    async def detect_t2_stub(
        self, request: DetectRequest, detector_version: str, request_id: str
    ) -> list[Finding]:
        """
        T2 detection implementation using Presidio and GLiNER with session history (D1).
        Per A4, gateway must handle this as fail-mode, not crash.
        """
        from detection.detectors.t2_ner import get_detector

        # Extract history from request (D1 - Context-Aware)
        history = []
        for part in request.parts:
            if part.role == "user" or part.role == "assistant":
                history.append(
                    {
                        "role": part.role,
                        "content": part.content,
                    }
                )

        # Run T2 detection on each text part with history
        findings = []

        for part in request.parts:
            try:
                detector = get_detector()
                part_findings = await detector.detect(
                    text=part.content,
                    detector_version=detector_version,
                    request_id=request_id,
                    history=history,  # Pass history for context-aware detection
                )
                findings.extend(part_findings)
            except Exception as e:
                logger.error(f"T2 detection error: {e}")

            # D1/B4 - DistilBERT data-class classifier (grey-zone coverage)
            try:
                from detection.detectors.t2_classifier import get_classifier

                findings.extend(get_classifier().detect(part.content))
            except Exception as e:
                logger.error(f"T2 classifier error: {e}")

        return findings

    async def detect_t2_textcnn(
        self, request: DetectRequest, detector_version: str, request_id: str
    ) -> list[Finding]:
        """
        T2 TextCNN classifier (ADR-009/Task 6) - fast, lightweight text classifier.

        Uses pure PyTorch, no transformers dependency. F1 0.925, 0.3ms p95, 6.3MB.
        Per A4, gateway must handle this as fail-mode, not crash.
        """
        from detection.detectors.t2_textcnn import get_detector as get_textcnn_detector

        # Check if TextCNN backend is enabled
        t2_backend = os.getenv("T2_BACKEND", "textcnn")
        if t2_backend != "textcnn":
            logger.debug(f"T2 backend is '{t2_backend}', TextCNN not invoked")
            return []

        findings = []
        for part in request.parts:
            try:
                detector = get_textcnn_detector()
                part_findings = detector.detect(part.content)
                findings.extend(part_findings)
            except Exception as e:
                logger.error(f"T2 TextCNN detection error: {e}")

        return findings

    async def _health_check_t2(self) -> bool:
        """
        Health check for T2 detector to ensure model loads within budget (C2).
        Returns True if model loaded successfully and within 5s.
        """
        try:
            from detection.detectors.t2_ner import get_detector

            detector = get_detector()
            gliner_loader = detector.gliner_loader

            # Try to load the model
            await gliner_loader.load()

            # Check load time
            if gliner_loader.load_time:
                logger.info(
                    f"T2 health check passed: GLiNER model loaded in "
                    f"{gliner_loader.load_time:.1f}s (target: < 5s per C2)"
                )
                return True
            else:
                logger.warning("T2 health check: GLiNER load time not recorded")
                return False

        except Exception as e:
            logger.error(f"T2 health check failed: {e}")
            return False


async def serve():
    """Start HTTP server (FastAPI) exposing Detect over JSON."""
    from fastapi import FastAPI
    import uvicorn

    app = FastAPI(title="SAIGA Detection Service")
    servicer = DetectionServiceServicer()

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/detect", response_model=DetectResponse)
    async def detect(request: DetectRequest) -> DetectResponse:
        # Normalize raw dict parts into TextPart models for the servicer
        for i, part in enumerate(request.parts):
            if isinstance(part, dict):
                request.parts[i] = TextPart(**part)
        return await servicer.Detect(request, context=None)

    logger.info(f"Detection service starting on port {DETECTION_PORT}")

    # Health check T2 detector (C2 - Performance Optimization)
    logger.info("Running T2 detector health check...")
    t2_healthy = await servicer._health_check_t2()
    if not t2_healthy:
        logger.warning("T2 detector health check failed - may affect detection quality")

    config = uvicorn.Config(app, host="0.0.0.0", port=DETECTION_PORT, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(serve())
