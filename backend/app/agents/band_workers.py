"""Persistent Band AI WebSocket workers for Band AI Desktop collaboration.

Usage:
  1. Verify 2-agent communication first:
     python -m app.agents.band_workers --mode two-agents
  2. Expand to all 5 specialist agents:
     python -m app.agents.band_workers --mode all-five
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from band import Agent
from band.adapters import PydanticAIAdapter, PydanticAIAdapterConfig
from pydantic_ai.models.groq import GroqModel, GroqModelSettings
from pydantic_ai.providers.groq import GroqProvider

from app.core.config import get_settings
from app.services.hindsight_service import HindsightService


def _hindsight_recall_tool(query: str) -> str:
    """Search Hindsight persistent memory for top relevant past incidents and fixes."""
    service = HindsightService()

    async def _run() -> str:
        items = await service.recall_incidents(query=query, limit=3)
        if not items:
            return "No historical incident records matched in Hindsight."
        return "\n---\n".join(f"[{m.memory_type}] {m.text[:260]}" for m in items)

    return asyncio.run(_run())


def _hindsight_reflect_tool(query: str) -> str:
    """Synthesize recurring incident patterns and verified fixes using Hindsight reflect()."""
    service = HindsightService()
    return asyncio.run(service.reflect_on_incidents(query=query[:300]))


def _build_groq_llm() -> GroqModel:
    settings = get_settings()
    if not settings.groq_api_key or settings.groq_api_key.startswith("gsk_your_"):
        raise RuntimeError("GROQ_API_KEY is required in .env to run Band AI agent workers.")
    model_name = settings.groq_fast_model or settings.groq_model
    return GroqModel(
        model_name,
        provider=GroqProvider(api_key=settings.groq_api_key),
        settings=GroqModelSettings(
            max_tokens=1000,
            groq_reasoning_effort="low",
            groq_service_tier="on_demand",
        ),
    )


async def _run_workers(mode: str) -> None:
    settings = get_settings()
    llm = _build_groq_llm()

    specs = [
        (
            "Incident Commander",
            settings.band_commander_agent_id,
            settings.band_commander_api_key,
            "Agent 1 (Incident Commander): triage logs concisely and @mention Memory Retrieval Agent.",
            None,
        ),
        (
            "Memory Retrieval Agent",
            settings.band_memory_agent_id,
            settings.band_memory_api_key,
            "Agent 2 (Memory Retrieval): use Hindsight recall/reflect tools once, then @mention Root Cause Analyst concisely.",
            [_hindsight_recall_tool, _hindsight_reflect_tool],
        ),
    ]

    if mode == "all-five":
        specs.extend(
            [
                (
                    "Root Cause Analyst",
                    settings.band_analyst_agent_id,
                    settings.band_analyst_api_key,
                    "Agent 3 (Root Cause Analyst): separate observed log facts, Hindsight history, and hypotheses; @mention Critic.",
                    None,
                ),
                (
                    "Critic and Verification Agent",
                    settings.band_critic_agent_id,
                    settings.band_critic_api_key,
                    "Agent 4 (Critic): check evidence citations, challenge unsupported claims, and @mention Resolution Reporter.",
                    None,
                ),
                (
                    "Resolution and Reporting Agent",
                    settings.band_reporter_agent_id,
                    settings.band_reporter_api_key,
                    "Agent 5 (Resolution Reporter): write concise report requiring human engineer approval before Hindsight retain.",
                    None,
                ),
            ]
        )

    missing = [name for name, aid, key, _, _ in specs if not aid or not key]
    if missing:
        raise RuntimeError(
            f"Missing Band AI credentials in .env for: {', '.join(missing)}. "
            "Register these agents in Band AI Desktop and populate BAND_*_AGENT_ID / BAND_*_API_KEY."
        )

    agents: list[Agent] = []
    for name, aid, key, prompt, tools in specs:
        adapter = PydanticAIAdapter(
            config=PydanticAIAdapterConfig(system_prompt=prompt),
            llm=llm,
            additional_tools=tools,
        )
        agent = Agent.create(
            adapter=adapter,
            agent_id=aid,
            api_key=key,
            ws_url=settings.band_ws_url,
            rest_url=settings.band_rest_url,
        )
        agents.append(agent)
        print(f"Registered Band AI worker: {name} ({aid})")

    await asyncio.gather(*(agent.run() for agent in agents))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run INCIDENTMIND Band AI collaborative workers.")
    parser.add_argument(
        "--mode",
        choices=["two-agents", "all-five"],
        default="two-agents",
        help="Start 2 agents first to verify Band Desktop handoffs, then expand to all-five.",
    )
    args = parser.parse_args()
    try:
        asyncio.run(_run_workers(args.mode))
    except Exception as exc:
        print(f"Band AI worker error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
