from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


SeverityType = Literal["critical", "high", "medium", "low"]
IncidentStatusType = Literal["open", "investigating", "awaiting_approval", "resolved", "closed"]
InvestigationModeType = Literal["without_memory", "with_memory"]
FeedbackDecisionType = Literal["approved", "rejected", "modified"]


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    description: str = Field(default="")
    service_name: str = Field(..., min_length=2, max_length=120)
    environment: str = Field(default="production", max_length=64)
    category: str = Field(default="database", max_length=64)
    severity: SeverityType = "high"
    raw_logs: str = Field(default="")


class IncidentStatusUpdate(BaseModel):
    status: IncidentStatusType


class EvidenceItem(BaseModel):
    source: Literal["current_logs", "hindsight_memory", "system_inference"]
    claim: str
    fact_status: Literal["observed_fact", "historical_verified", "hypothesis"]
    citation: str = ""


class TroubleshootingStep(BaseModel):
    step_number: int
    action: str
    rationale: str
    requires_human_approval: bool = True
    risk_level: Literal["low", "medium", "high"] = "medium"


class RecalledMemoryItem(BaseModel):
    memory_id: str | None = None
    memory_type: str = "experience"
    text: str
    context: str | None = None
    occurred_at: str | None = None
    score: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CriticVerdict(BaseModel):
    approved_for_reporting: bool
    challenges_raised: list[str] = Field(default_factory=list)
    unsupported_claims_flagged: list[str] = Field(default_factory=list)
    verification_notes: str = ""
    revised_by_analyst: bool = False


class AgentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    investigation_id: str
    step_order: int
    agent_role: str
    agent_display_name: str
    target_agent: str | None = None
    event_type: str
    transport: str
    band_message_id: str | None = None
    summary: str
    payload_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class InvestigationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    mode: str
    collaboration_backend: str
    band_room_id: str | None = None
    status: str
    root_cause_summary: str
    confidence_score: float
    confidence_explanation: str
    uncertainty_notes: str
    evidence_json: list[dict[str, Any]] = Field(default_factory=list)
    recommended_steps_json: list[dict[str, Any]] = Field(default_factory=list)
    recalled_memories_json: list[dict[str, Any]] = Field(default_factory=list)
    hindsight_reflection: str
    critic_verdict_json: dict[str, Any] = Field(default_factory=dict)
    final_report_markdown: str
    error_message: str | None = None
    duration_ms: int
    created_at: datetime
    completed_at: datetime | None = None
    agent_events: list[AgentEventOut] = Field(default_factory=list)


class FeedbackCreate(BaseModel):
    engineer_name: str = Field(default="On-Call Engineer", min_length=2, max_length=120)
    decision: FeedbackDecisionType
    actual_root_cause: str = Field(..., min_length=5)
    actual_resolution_steps: str = Field(..., min_length=5)
    outcome_notes: str = Field(default="")


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    investigation_id: str
    engineer_name: str
    decision: str
    actual_root_cause: str
    actual_resolution_steps: str
    outcome_notes: str
    retained_in_hindsight: bool
    hindsight_bank_id: str | None = None
    hindsight_retain_error: str | None = None
    hindsight_retained_at: datetime | None = None
    created_at: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_code: str
    title: str
    description: str
    service_name: str
    environment: str
    category: str
    severity: str
    status: str
    raw_logs: str
    error_signature: str
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None


class IncidentDetailOut(IncidentOut):
    investigations: list[InvestigationOut] = Field(default_factory=list)
    feedback_entries: list[FeedbackOut] = Field(default_factory=list)


class ComparisonOut(BaseModel):
    incident_id: str
    incident_code: str
    without_memory: InvestigationOut
    with_memory: InvestigationOut
    confidence_delta: float
    historical_matches_count: int
    differences_summary: list[str]


class MemoryQueryResponse(BaseModel):
    bank_id: str
    query: str
    available: bool
    error: str | None = None
    error_type: Literal["quota_exhausted", "unavailable", "internal_error"] | None = None
    retry_after_seconds: int | None = None
    results: list[RecalledMemoryItem] = Field(default_factory=list)
    reflection: str | None = None


class OverviewAnalyticsOut(BaseModel):
    total_incidents: int
    critical_incidents: int
    open_incidents: int
    resolved_incidents: int
    awaiting_approval_incidents: int
    verified_learnings_count: int
    severity_breakdown: list[dict[str, Any]]
    category_breakdown: list[dict[str, Any]]
    confidence_comparison: list[dict[str, Any]]
    recent_incidents: list[IncidentOut]


class HealthStatusOut(BaseModel):
    status: str
    database_connected: bool
    groq_configured: bool
    hindsight_reachable: bool
    hindsight_url: str
    hindsight_error: str | None = None
    band_configured: bool
    band_two_agent_configured: bool
    band_rest_url: str
