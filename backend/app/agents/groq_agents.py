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
        model_settings=_agent_settings(380),
        retries=2,
        system_prompt=(
            "Agent 1 (Incident Commander): triage logs, extract key error signals, "
            "build a concise Hindsight query, and write a brief @memory-retriever handoff."
        ),
    )


def build_analyst_agent() -> Agent[None, RootCauseDraft]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(RootCauseDraft),
        model_settings=_agent_settings(900),
        retries=2,
        system_prompt=(
            "Agent 3 (Root Cause Analyst): correlate logs and recalled Hindsight memories. "
            "Distinguish observed_fact (logs), historical_verified (Hindsight only), and hypothesis. "
            "Never fabricate history; output concise JSON."
        ),
    )


def build_critic_agent() -> Agent[None, CriticVerification]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(CriticVerification),
        model_settings=_agent_settings(450),
        retries=2,
        system_prompt=(
            "Agent 4 (Critic & Verifier): verify draft claims against logs and Hindsight records. "
            "Flag unsupported leaps; set approved_for_reporting=False only for major gaps, else True."
        ),
    )


def build_reporter_agent() -> Agent[None, FinalResolutionReport]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(FinalResolutionReport),
        model_settings=_agent_settings(900),
        retries=2,
        system_prompt=(
            "Agent 5 (Resolution Reporter): write a concise Markdown report (<=180 words) from the verified draft "
            "and critic verdict. Populate human_approval_required_notice; keep recommended_steps=[] unless modified."
        ),
    )
