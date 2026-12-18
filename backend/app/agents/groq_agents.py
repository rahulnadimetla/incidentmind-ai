from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.models.groq import GroqModel, GroqModelSettings
from pydantic_ai.providers.groq import GroqProvider

from app.agents.schemas import (
    CommanderTriage,
    CriticVerification,
    FinalResolutionReport,
    RootCauseDraft,
)
from app.core.config import get_settings


def _get_groq_model(*, fast: bool = False) -> GroqModel:
    settings = get_settings()
    if not settings.groq_api_key or settings.groq_api_key.startswith("gsk_your_"):
        raise RuntimeError(
            "GROQ_API_KEY is missing or still set to placeholder in .env. "
            "Set a valid Groq API key to run LLM-powered agent reasoning."
        )
    # Route all agents to openai/gpt-oss-20b by default and never fall back to 120b automatically.
    model_name = settings.groq_fast_model if fast else settings.groq_model
    return GroqModel(
        model_name,
        provider=GroqProvider(api_key=settings.groq_api_key),
    )


def build_authorized_fallback_model(failed_model_name: str) -> GroqModel | None:
    """Return an explicitly configured fallback Groq model, never defaulting to 120b."""
    settings = get_settings()
    candidate = (settings.groq_fallback_model or "").strip()
    if not candidate or candidate == failed_model_name or candidate == "openai/gpt-oss-120b":
        return None
    if not settings.groq_api_key or settings.groq_api_key.startswith("gsk_your_"):
        return None
    return GroqModel(
        candidate,
        provider=GroqProvider(api_key=settings.groq_api_key),
    )


def _agent_settings(max_tokens: int) -> GroqModelSettings:
    return GroqModelSettings(
        max_tokens=max_tokens,
        groq_reasoning_effort="low",
        groq_service_tier="on_demand",
    )


def build_commander_agent() -> Agent[None, CommanderTriage]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(CommanderTriage),
        model_settings=_agent_settings(700),
        retries=2,
        system_prompt=(
            "Agent 1 (Incident Commander): output complete valid JSON. Triage logs concisely (<=120 chars/field), "
            "extract up to 4 key_log_signals, build a short Hindsight query, and brief @memory-retriever handoff."
        ),
    )


def build_analyst_agent() -> Agent[None, RootCauseDraft]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(RootCauseDraft),
        model_settings=_agent_settings(1400),
        retries=2,
        system_prompt=(
            "Agent 3 (Root Cause Analyst): correlate logs and recalled Hindsight memories into complete valid JSON. "
            "Distinguish observed_fact (logs), historical_verified (Hindsight only), and hypothesis. "
            "Keep evidence <=4 unique concise items (<=150 chars each), alternative_hypotheses <=2, recommended_steps <=3. "
            "If evidence is incomplete, state root cause as probable (not confirmed) and preserve uncertainty. "
            "Never fabricate history."
        ),
    )


def build_critic_agent() -> Agent[None, CriticVerification]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(CriticVerification),
        model_settings=_agent_settings(850),
        retries=2,
        system_prompt=(
            "Agent 4 (Critic & Verifier): output complete valid JSON. Compare every root-cause claim against its "
            "fact_status (observed_fact, historical_verified, hypothesis). Never describe a hypothesis as verified or claim "
            "all claims are supported when hypotheses/uncertainty exist. Keep challenges_raised and "
            "unsupported_claims_flagged <=3 concise items each, and verification_notes/handoff_message <=140 chars."
        ),
    )


def build_reporter_agent() -> Agent[None, FinalResolutionReport]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(FinalResolutionReport),
        model_settings=_agent_settings(1400),
        retries=2,
        system_prompt=(
            "Agent 5 (Resolution Reporter): output complete valid JSON strictly matching evidence classifications and "
            "critic verdict. Keep verified_facts <=3, hypotheses <=3, historical_lessons_applied <=2, recommended_steps=[], "
            "executive_summary <=140 chars, and report_markdown concise (<=110 words). Never present hypotheses as verified "
            "facts; if incomplete, state probable (not confirmed) and preserve uncertainty/alternatives."
        ),
    )
