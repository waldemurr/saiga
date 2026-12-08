"""
Contract types for SAIGA v0.

These are Python dataclasses that mirror the JSON schemas in contracts/v0/*.json.
They serve as the boundary between gateway and detection service.
"""

import time
from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class Finding(BaseModel):
    """One detection of sensitive content by one detector."""

    finding_id: str
    schema_version: str = "0.0.1"
    tenant_id: str = "ten_default"
    request_id: str
    session_id: Optional[str] = None
    direction: str = "incoming"
    data_class: str
    entity_type: Optional[str] = None
    taxonomy_version: str = "0"
    tier: str = "T1"
    confidence: float
    validated: bool = False
    detector_id: str
    detector_version: str
    evidence_ref: dict
    created_at: datetime = Field(default_factory=datetime.utcnow)
    ext: Optional[dict] = None


class Event(BaseModel):
    """Append-only audit/telemetry record (no raw text per A5)."""

    event_id: str
    schema_version: str = "0.0.1"
    type: str
    severity: str = "info"
    occurred_at: Optional[datetime] = Field(default_factory=datetime.utcnow)
    tenant_id: str = "ten_default"
    actor: dict
    raw_text: str = "none"
    request_id: Optional[str] = None
    session_id: Optional[str] = None
    decision_id: Optional[str] = None
    policy_id: Optional[str] = None
    policy_version: Optional[int] = None
    key_id: Optional[str] = None
    payload: Optional[dict] = None
    excerpt_ref: Optional[str] = None


class DetectorStatus(BaseModel):
    """Status of a detector."""

    detector_id: str
    detector_version: str
    status: str  # "ok", "timeout", "unavailable", "error"
    latency_ms: float
    covered_classes: List[str]


class DetectRequest(BaseModel):
    """Request to detect sensitive content."""

    request_id: str
    tenant_id: str = "ten_default"
    session_id: Optional[str] = None
    direction: str = "incoming"
    deadline_ms: int
    policy: dict
    label_rank: Optional[int] = 0
    tiers: Optional[List[str]] = ["T1", "T2"]
    parts: List["TextPart"]


class DetectResponse(BaseModel):
    """Response from detection service."""

    request_id: str
    direction: str
    findings: List[Finding]
    detectors: List[DetectorStatus]
    total_ms: float


class TextPart(BaseModel):
    """Single text part in a request."""

    message_index: int
    part_index: int
    role: str  # "system", "user", "assistant", "tool"
    content_type: str  # "text", "code", "json", "table"
    content: str


# Convenience functions for creating common types
def create_finding(
    request_id: str,
    data_class: str,
    detector_id: str,
    detector_version: str,
    confidence: float,
    evidence_ref: dict,
    tier: str = "T1",
    entity_type: Optional[str] = None,
    validated: bool = False,
) -> Finding:
    """Factory function for creating a Finding."""
    return Finding(
        finding_id=f"find_{time.time_ns()}",
        schema_version="0.0.1",
        tenant_id="ten_default",
        request_id=request_id,
        data_class=data_class,
        entity_type=entity_type,
        taxonomy_version="0",
        tier=tier,
        confidence=confidence,
        validated=validated,
        detector_id=detector_id,
        detector_version=detector_version,
        evidence_ref=evidence_ref,
    )
