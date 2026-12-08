"""Event Sink - Async producer to PostgreSQL (C5)."""

import asyncio
import logging
import time
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from contracts.types import Event, Finding
from db import AsyncSessionLocal
from db.models import Event, Decision, Finding as FindingDB

# Configure logging
logger = logging.getLogger(__name__)


class EventSink:
    """Event sink for persisting events and decisions to PostgreSQL."""

    def __init__(self, db_url: str):
        """
        Initialize event sink.

        Args:
            db_url: PostgreSQL connection URL
        """
        self.db_url = db_url

    async def emit_event(self, event: Event) -> str:
        """
        Persist an event to PostgreSQL.

        Args:
            event: Event to persist

        Returns:
            Event ID
        """
        async with AsyncSessionLocal() as session:
            db_event = Event(
                event_id=event.event_id,
                schema_version=event.schema_version,
                type=event.type,
                severity=event.severity,
                occurred_at=event.occurred_at
                if isinstance(event.occurred_at, datetime)
                else datetime.fromisoformat(str(event.occurred_at)),
                tenant_id=event.tenant_id,
                actor_json=event.actor,
                raw_text=event.raw_text,
                request_id=event.request_id,
                session_id=event.session_id,
                decision_id=event.decision_id,
                policy_id=event.policy_id,
                policy_version=event.policy_version,
                payload_json=event.payload,
            )

            session.add(db_event)
            await session.commit()

            logger.debug(f"Event persisted: {event.event_id} ({event.type})")
            return event.event_id

    async def emit_decision(
        self,
        decision_id: str,
        event_id: str,
        session_id: str,
        action: str,
        fail_mode_used: str,
        policy_version: int,
        latency_ms: int,
        findings: list[Finding],
    ) -> None:
        """
        Persist a decision with its findings.

        Args:
            decision_id: Decision ID
            event_id: Associated event ID
            session_id: Session identifier
            action: Decision action (allow | warn | block | redact)
            fail_mode_used: Fail mode used
            policy_version: Policy version
            latency_ms: Detection latency
            findings: List of findings
        """
        async with AsyncSessionLocal() as session:
            # Create decision
            db_decision = Decision(
                decision_id=decision_id,
                event_id=event_id,
                session_id=session_id,
                action=action,
                fail_mode_used=fail_mode_used,
                policy_version=policy_version,
                latency_ms=latency_ms,
            )

            session.add(db_decision)

            # Create findings (contract dicts or objects)
            for finding in findings or []:
                if isinstance(finding, dict):
                    f_get = finding.get
                else:
                    f_get = lambda name, default=None: getattr(finding, name, default)  # noqa: E731
                evidence = f_get("evidence_ref", {}) or {}
                db_finding = FindingDB(
                    finding_id=f_get("finding_id") or f"find_{decision_id}_{len(findings or [])}",
                    decision_id=decision_id,
                    data_class=f_get("data_class", "unknown"),
                    detector=f_get("detector_id", "t1"),
                    detector_version=f_get("detector_version", "1.0.0"),
                    confidence=f_get("confidence", 0.0),
                    evidence_ref=str(evidence)[:64] or "none",
                    spans_json=evidence.get("spans"),
                )

                session.add(db_finding)

            await session.commit()

            logger.debug(f"Decision persisted: {decision_id} (action={action})")

    async def get_recent_decisions(
        self,
        limit: int = 100,
        action: Optional[str] = None,
    ) -> list[dict]:
        """
        Get recent decisions from PostgreSQL.

        Args:
            limit: Maximum number of decisions to return
            action: Filter by action (optional)

        Returns:
            List of decision summaries
        """
        async with AsyncSessionLocal() as session:
            query = select(Decision).order_by(Decision.created_at.desc()).limit(limit)

            if action:
                query = query.where(Decision.action == action)

            result = await session.execute(query)
            decisions = result.scalars().all()

            return [
                {
                    "decision_id": d.decision_id,
                    "session_id": d.session_id,
                    "action": d.action,
                    "fail_mode_used": d.fail_mode_used,
                    "latency_ms": d.latency_ms,
                    "created_at": d.created_at.isoformat(),
                }
                for d in decisions
            ]

    async def get_findings_by_decision(self, decision_id: str) -> list[dict]:
        """
        Get findings for a specific decision.

        Args:
            decision_id: Decision ID

        Returns:
            List of findings
        """
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(FindingDB).where(FindingDB.decision_id == decision_id)
            )
            findings = result.scalars().all()

            return [
                {
                    "finding_id": f.finding_id,
                    "data_class": f.data_class,
                    "detector": f.detector,
                    "detector_version": f.detector_version,
                    "confidence": f.confidence,
                    "evidence_ref": f.evidence_ref,
                }
                for f in findings
            ]


# Global event sink instance
_event_sink: Optional[EventSink] = None


def get_event_sink() -> EventSink:
    """Get or create event sink instance."""
    global _event_sink
    if _event_sink is None:
        from dotenv import load_dotenv
        import os

        load_dotenv()
        db_url = os.getenv(
            "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/saiga"
        )
        _event_sink = EventSink(db_url=db_url)
    return _event_sink
