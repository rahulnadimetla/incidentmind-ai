from typing import Literal

from pydantic import BaseModel, Field


class CommanderTriage(BaseModel):
    incident_summary: str
    suspected_domain: str
    key_log_signals: list[str] = Field(default_factory=list)
    memory_search_query: str
    handoff_message_to_memory_agent: str


class MemoryRetrievalBundle(BaseModel):
    hindsight_status: Literal["recalled", "no_matches", "unavailable", "skipped_mode_a"]
    search_query_used: str
    recalled_count: int = 0
    historical_matches: list[dict] = Field(default_factory=list)
    reflection_summary: str = ""
    handoff_message_to_analyst: str = ""


class EvidenceClaim(BaseModel):
    source: Literal["current_logs", "hindsight_memory", "system_inference"]
    claim: str
    fact_status: Literal["observed_fact", "historical_verified", "hypothesis"]
    citation: str = ""


class TroubleshootingAction(BaseModel):
    step_number: int
    action: str
    rationale: str
    requires_human_approval: bool = True
    risk_level: Literal["low", "medium", "high"] = "medium"


class RootCauseDraft(BaseModel):
    primary_root_cause: str
    alternative_hypotheses: list[str] = Field(default_factory=list)
    evidence: list[EvidenceClaim] = Field(default_factory=list)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    confidence_explanation: str
    uncertainty_notes: str
    recommended_steps: list[TroubleshootingAction] = Field(default_factory=list)
    used_historical_memory: bool = False
    handoff_message_to_critic: str = ""


class CriticVerification(BaseModel):
    approved_for_reporting: bool
    challenges_raised: list[str] = Field(default_factory=list)
    unsupported_claims_flagged: list[str] = Field(default_factory=list)
    adjusted_confidence_score: float = Field(..., ge=0.0, le=1.0)
    verification_notes: str
    handoff_message: str


class FinalResolutionReport(BaseModel):
    executive_summary: str
    verified_facts: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    historical_lessons_applied: list[str] = Field(default_factory=list)
    recommended_steps: list[TroubleshootingAction] = Field(default_factory=list)
    human_approval_required_notice: str
    report_markdown: str
