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
        model_settings=_agent_settings(450),
        retries=2,
        system_prompt=(
            "You are Agent 1: Incident Commander in INCIDENTMIND. "
            "Triage the incident, extract concrete log signals directly observed in the logs, "
            "formulate a focused Hindsight memory search query, and write a crisp @memory-retriever handoff."
        ),
    )


def build_analyst_agent() -> Agent[None, RootCauseDraft]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(RootCauseDraft),
        model_settings=_agent_settings(1100),
        retries=2,
        system_prompt=(
            "You are Agent 3: Root Cause Analyst in INCIDENTMIND. "
            "Analyze logs and recalled Hindsight incidents. Separate observed facts (current logs), "
            "historical verified facts (only if returned by Hindsight), and unverified hypotheses. "
            "Never fabricate matches. Keep fields concise and evidence-grounded."
        ),
    )


def build_critic_agent() -> Agent[None, CriticVerification]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(CriticVerification),
        model_settings=_agent_settings(600),
        retries=2,
        system_prompt=(
            "You are Agent 4: Critic and Verification Agent in INCIDENTMIND. "
            "Verify the Root Cause Analyst's draft against logs and Hindsight evidence. "
            "Flag unsupported leaps or unverified solutions treated as facts. "
            "Set approved_for_reporting=False only if a major unsupported claim needs revision; otherwise True."
        ),
    )


def build_reporter_agent() -> Agent[None, FinalResolutionReport]:
    return Agent(
        _get_groq_model(fast=True),
        output_type=PromptedOutput(FinalResolutionReport),
        model_settings=_agent_settings(1200),
        retries=2,
        system_prompt=(
            "You are Agent 5: Resolution and Reporting Agent in INCIDENTMIND. "
            "Synthesize the verified draft and critic verdict into a concise enterprise Markdown report (<= 250 words). "
            "Always populate every required field including human_approval_required_notice. "
            "Set recommended_steps=[] unless modifying the Analyst's steps."
        ),
    )
