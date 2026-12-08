"""Initial schema for SAIGA Event Sink (v0).

Revision ID: 001
Revises:
Create Date: 2026-11-26

Event table MUST NOT have a `raw_text` column (A5).
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # Events table (no raw text per A5)
    op.create_table(
        "events",
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(32), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("actor_json", postgresql.JSON(), nullable=False),
        sa.Column("raw_text", sa.String(64), nullable=False, server_default="none"),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("session_id", sa.String(64), nullable=True),
        sa.Column("decision_id", sa.String(64), nullable=True),
        sa.Column("policy_id", sa.String(64), nullable=True),
        sa.Column("policy_version", sa.Integer(), nullable=True),
        sa.Column("payload_json", postgresql.JSON(), nullable=True),
    )
    op.create_index("ix_events_event_id", "events", ["event_id"])
    op.create_index("ix_events_session_id", "events", ["session_id"])
    op.create_index("ix_events_request_id", "events", ["request_id"])
    op.create_index("ix_events_occurred_at", "events", ["occurred_at"])

    # Decisions table
    op.create_table(
        "decisions",
        sa.Column("decision_id", sa.String(64), primary_key=True),
        sa.Column("event_id", sa.String(64), sa.ForeignKey("events.event_id"), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),  # allow | warn | block | redact
        sa.Column("fail_mode_used", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_decisions_session_id", "decisions", ["session_id"])
    op.create_index("ix_decisions_action", "decisions", ["action"])
    op.create_index("ix_decisions_created_at", "decisions", ["created_at"])

    # Findings table
    op.create_table(
        "findings",
        sa.Column("finding_id", sa.String(64), primary_key=True),
        sa.Column(
            "decision_id", sa.String(64), sa.ForeignKey("decisions.decision_id"), nullable=False
        ),
        sa.Column("data_class", sa.String(64), nullable=False),
        sa.Column("detector", sa.String(32), nullable=False),  # t1 or t2
        sa.Column("detector_version", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_ref", sa.String(64), nullable=False),
        sa.Column("spans_json", postgresql.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_findings_decision_id", "findings", ["decision_id"])
    op.create_index("ix_findings_data_class", "findings", ["data_class"])
    op.create_index("ix_findings_detector", "findings", ["detector"])


def downgrade():
    op.drop_index("ix_findings_detector", table_name="findings")
    op.drop_index("ix_findings_data_class", table_name="findings")
    op.drop_index("ix_findings_decision_id", table_name="findings")
    op.drop_table("findings")

    op.drop_index("ix_decisions_created_at", table_name="decisions")
    op.drop_index("ix_decisions_action", table_name="decisions")
    op.drop_index("ix_decisions_session_id", table_name="decisions")
    op.drop_table("decisions")

    op.drop_index("ix_events_occurred_at", table_name="events")
    op.drop_index("ix_events_request_id", table_name="events")
    op.drop_index("ix_events_session_id", table_name="events")
    op.drop_index("ix_events_event_id", table_name="events")
    op.drop_table("events")
