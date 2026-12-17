from datetime import datetime, timezone
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    service_name: Mapped[str] = mapped_column(String(120), index=True)
    environment: Mapped[str] = mapped_column(String(64), default="production")
    category: Mapped[str] = mapped_column(String(64), default="database")
    severity: Mapped[str] = mapped_column(String(32), default="high", index=True)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    raw_logs: Mapped[str] = mapped_column(Text, default="")
    error_signature: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    investigations: Mapped[list["Investigation"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="desc(Investigation.created_at)",
    )
    feedback_entries: Mapped[list["ResolutionFeedback"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="desc(ResolutionFeedback.created_at)",
    )


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(32), index=True)  # without_memory | with_memory
    collaboration_backend: Mapped[str] = mapped_column(String(64), default="local_pipeline")
    band_room_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    root_cause_summary: Mapped[str] = mapped_column(Text, default="")
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0)
    confidence_explanation: Mapped[str] = mapped_column(Text, default="")
    uncertainty_notes: Mapped[str] = mapped_column(Text, default="")
    evidence_json: Mapped[list[dict]] = mapped_column(JSON, default=list)
    recommended_steps_json: Mapped[list[dict]] = mapped_column(JSON, default=list)
    recalled_memories_json: Mapped[list[dict]] = mapped_column(JSON, default=list)
    hindsight_reflection: Mapped[str] = mapped_column(Text, default="")
    critic_verdict_json: Mapped[dict] = mapped_column(JSON, default=dict)
    final_report_markdown: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    incident: Mapped["Incident"] = relationship(back_populates="investigations")
    agent_events: Mapped[list["AgentEvent"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="AgentEvent.created_at",
    )
    feedback_entries: Mapped[list["ResolutionFeedback"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
    )


class AgentEvent(Base):
    __tablename__ = "agent_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    step_order: Mapped[int] = mapped_column(Integer, default=0)
    agent_role: Mapped[str] = mapped_column(String(64))
    agent_display_name: Mapped[str] = mapped_column(String(120))
    target_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64))
    transport: Mapped[str] = mapped_column(String(64), default="groq_pydantic_ai")
    band_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    investigation: Mapped["Investigation"] = relationship(back_populates="agent_events")


class ResolutionFeedback(Base):
    __tablename__ = "resolution_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    investigation_id: Mapped[str] = mapped_column(ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    engineer_name: Mapped[str] = mapped_column(String(120), default="On-Call Engineer")
    decision: Mapped[str] = mapped_column(String(32))  # approved | rejected | modified
    actual_root_cause: Mapped[str] = mapped_column(Text)
    actual_resolution_steps: Mapped[str] = mapped_column(Text)
    outcome_notes: Mapped[str] = mapped_column(Text, default="")
    retained_in_hindsight: Mapped[bool] = mapped_column(Boolean, default=False)
    hindsight_bank_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    hindsight_retain_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    hindsight_retained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    incident: Mapped["Incident"] = relationship(back_populates="feedback_entries")
    investigation: Mapped["Investigation"] = relationship(back_populates="feedback_entries")
