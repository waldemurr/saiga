"""Database models for SAIGA Event Sink."""

from sqlalchemy import Column, String, Integer, Float, DateTime, ForeignKey, JSON
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from sqlalchemy.dialects import postgresql

from db import Base


class Event(Base):
    """Audit events (no raw text per A5)."""

    __tablename__ = "events"

    event_id = Column(String(64), primary_key=True)
    schema_version = Column(String(32), nullable=False)
    type = Column(String(64), nullable=False)
    severity = Column(String(32), nullable=False)
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    tenant_id = Column(String(64), nullable=False)
    actor_json = Column(JSON, nullable=False)
    raw_text = Column(String(64), nullable=False, server_default="none")
    request_id = Column(String(64), nullable=True)
    session_id = Column(String(64), nullable=True)
    decision_id = Column(String(64), nullable=True)
    policy_id = Column(String(64), nullable=True)
    policy_version = Column(Integer, nullable=True)
    payload_json = Column(JSON, nullable=True)

    # Relationship to decisions
    decisions = relationship("Decision", back_populates="event", cascade="all, delete-orphan")


class Decision(Base):
    """Gateway decisions."""

    __tablename__ = "decisions"

    decision_id = Column(String(64), primary_key=True)
    event_id = Column(String(64), ForeignKey("events.event_id"), nullable=False)
    session_id = Column(String(64), nullable=False)
    action = Column(String(32), nullable=False)  # allow | warn | block | redact
    fail_mode_used = Column(String(64), nullable=False)
    policy_version = Column(Integer, nullable=False)
    latency_ms = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationship to event
    event = relationship("Event", back_populates="decisions")

    # Relationship to findings
    findings = relationship("Finding", back_populates="decision", cascade="all, delete-orphan")


class Finding(Base):
    """Detection findings."""

    __tablename__ = "findings"

    finding_id = Column(String(64), primary_key=True)
    decision_id = Column(String(64), ForeignKey("decisions.decision_id"), nullable=False)
    data_class = Column(String(64), nullable=False)
    detector = Column(String(32), nullable=False)  # t1 or t2
    detector_version = Column(String(32), nullable=False)
    confidence = Column(Float, nullable=False)
    evidence_ref = Column(String(64), nullable=False)
    spans_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationship to decision
    decision = relationship("Decision", back_populates="findings")


class Fingerprint(Base):
    """Fingerprint entries for known secrets (C4)."""

    __tablename__ = "fingerprints"

    id = Column(String(64), primary_key=True)
    name = Column(String(256), nullable=False)
    content_hash = Column(String(64), nullable=False, index=True)
    simhash = Column(String(64), nullable=False, index=True)
    data_class = Column(String(64), nullable=False)
    tags = Column(String(256), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class VaultEntry(Base):
    """Vault entries: placeholder <-> encrypted value, per session (ADR-003)."""

    __tablename__ = "vault_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), nullable=False, index=True)
    entity_id = Column(String(512), nullable=False)  # Encrypted
    working_token = Column(String(128), nullable=False, unique=True, index=True)
    restore_policy = Column(String(32), nullable=False, default="warn")
    ttl = Column(Integer, nullable=False, default=3600)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
