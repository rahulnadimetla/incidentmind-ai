from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import math
import re
import time
from typing import Any

from app.agents.groq_agents import (
    build_analyst_agent,
    build_authorized_fallback_model,
    build_commander_agent,
    build_critic_agent,
    build_reporter_agent,
)
from app.agents.schemas import (
    CommanderTriage,
    CriticVerification,
    FinalResolutionReport,
    MemoryRetrievalBundle,
    RootCauseDraft,
)
from app.core.config import get_settings
from app.models.models import Incident
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


@dataclass
class AgentStepRecord:
    step_order: int
    agent_role: str
    agent_display_name: str
    target_agent: str | None
    event_type: str
    transport: str
    summary: str
    payload_json: dict[str, Any] = field(default_factory=dict)
    band_message_id: str | None = None


_SIGNAL_LOG_RE = re.compile(r"(error|warn|fatal|exception|timeout|exhausted|failed|refused|50[0-9]|429|401)", re.I)


def _compact_logs(raw_logs: str, max_chars: int = 950) -> str:
    lines = [line.rstrip() for line in (raw_logs or "").splitlines() if line.strip()]
    cleaned = "\n".join(lines)
    if len(cleaned) <= max_chars:
        return cleaned
    high_signal = [line for line in lines if _SIGNAL_LOG_RE.search(line)]
    if high_signal:
        prioritized = "\n".join(high_signal)
        if len(prioritized) <= max_chars:
            return prioritized
        head = max_chars // 2 - 20
        tail = max_chars - head - 28
        return f"{prioritized[:head]}\n...[truncated logs]...\n{prioritized[-tail:]}"
    head = max_chars // 2 - 20
    tail = max_chars - head - 28
    return f"{cleaned[:head]}\n...[truncated logs]...\n{cleaned[-tail:]}"


def _compact_memories(
    recalled_dicts: list[dict[str, Any]],
    *,
    max_items: int = 3,
    max_chars: int = 260,
) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in recalled_dicts:
        text = str(m.get("text") or "").strip()
        key = " ".join(text.lower().split())[:160]
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        deduped.append(
            {
                "type": m.get("memory_type"),
                "occurred_at": m.get("occurred_at"),
                "score": round(float(m["score"]), 3) if isinstance(m.get("score"), (int, float)) else None,
                "text": text[:max_chars],
            }
        )
        if len(deduped) >= max_items:
            break
    return deduped


_QUOTA_COOLDOWN_UNTIL: dict[str, tuple[float, bool, str]] = {}


def clear_quota_cooldowns() -> None:
    """Clear in-process quota cooldown tracking (used in tests)."""
    _QUOTA_COOLDOWN_UNTIL.clear()


def _agent_model_name(agent: Any) -> str:
    return str(getattr(getattr(agent, "model", None), "model_name", "") or "unknown")


def _active_cooldown(model_name: str) -> tuple[int, bool, str] | None:
    entry = _QUOTA_COOLDOWN_UNTIL.get(model_name)
    if entry is None:
        return None
    until_ts, is_daily, reason = entry
    remaining = int(math.ceil(until_ts - time.monotonic()))
    if remaining <= 0:
        _QUOTA_COOLDOWN_UNTIL.pop(model_name, None)
        return None
    return remaining, is_daily, reason


def _record_cooldown(model_name: str, retry_after: int | None, is_daily: bool, reason: str) -> None:
    if model_name == "unknown":
        return
    duration = min(float(retry_after) if retry_after else (300.0 if is_daily else 30.0), 3600.0)
    _QUOTA_COOLDOWN_UNTIL[model_name] = (time.monotonic() + max(1.0, duration), is_daily, reason)


class GroqQuotaExhaustedError(RuntimeError):
    """Raised when Groq rate or daily token quota is exhausted."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int | None = None,
        is_daily_limit: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.is_daily_limit = is_daily_limit


def _extract_retry_after_seconds(exc: Exception) -> int | None:
    for candidate in (exc, getattr(exc, "__cause__", None)):
        if candidate is None:
            continue
        headers = getattr(candidate, "headers", None)
        if headers is None and getattr(candidate, "response", None) is not None:
            headers = getattr(candidate.response, "headers", None)
        if headers and hasattr(headers, "get"):
            ra = headers.get("retry-after") or headers.get("Retry-After")
            if ra:
                try:
                    return max(1, int(math.ceil(float(str(ra).strip()))))
                except ValueError:
                    pass

    msg = str(exc)
    m = re.search(
        r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*([0-9]+(?:\.[0-9]+)?)s",
        msg,
        flags=re.IGNORECASE,
    )
    if m:
        hours = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = float(m.group(3) or 0.0)
        return max(1, int(math.ceil(hours * 3600 + mins * 60 + secs)))
    return None


def _is_rate_limit_exception(exc: Exception) -> bool:
    msg = str(exc).lower()
    if getattr(exc, "status_code", None) == 429:
        return True
    if "429" in msg or "rate_limit_exceeded" in msg or "rate limit reached" in msg:
        return True
    return "tokens per day" in msg or "(tpd)" in msg


def _is_daily_or_hard_quota(msg: str, retry_after: int | None) -> bool:
    low = msg.lower()
    if "tokens per day" in low or "(tpd)" in low:
        return True
    if retry_after is not None and retry_after > 60:
        return True
    return False


async def _try_authorized_fallback(agent: Any, prompt: str, failed_model: str) -> Any | None:
    if not hasattr(agent, "override"):
        return None
    fallback_model = build_authorized_fallback_model(failed_model)
    if fallback_model is None:
        return None
    if _active_cooldown(str(fallback_model.model_name)) is not None:
        return None
    with agent.override(model=fallback_model):
        return await agent.run(prompt)


async def _run_agent_with_rate_limit_retry(agent: Any, prompt: str, *, max_attempts: int = 2) -> Any:
    model_name = _agent_model_name(agent)
    cooldown = _active_cooldown(model_name)
    if cooldown is not None:
        remaining, is_daily, reason = cooldown
        fb_res = await _try_authorized_fallback(agent, prompt, model_name)
        if fb_res is not None:
            return fb_res
        raise GroqQuotaExhaustedError(
            f"{reason} (cooldown active; retry after ~{remaining}s). No AI output was fabricated.",
            retry_after_seconds=remaining,
            is_daily_limit=is_daily,
        )

    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return await agent.run(prompt)
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if not _is_rate_limit_exception(exc):
                raise

            retry_after = _extract_retry_after_seconds(exc)
            is_daily = _is_daily_or_hard_quota(msg, retry_after)
            # Fail fast on daily (TPD) quota exhaustion instead of hanging in retries.
            if is_daily:
                wait_hint = f" Retry after ~{retry_after}s." if retry_after else ""
                err_msg = (
                    f"Groq daily token limit (TPD) exhausted.{wait_hint} "
                    "Please wait for quota reset or update billing/model settings; no AI output was fabricated."
                )
                _record_cooldown(model_name, retry_after, True, "Groq daily token limit (TPD) exhausted")
                fb_res = await _try_authorized_fallback(agent, prompt, model_name)
                if fb_res is not None:
                    return fb_res
                raise GroqQuotaExhaustedError(
                    err_msg,
                    retry_after_seconds=retry_after,
                    is_daily_limit=True,
                ) from exc

            # Single-request payload oversized without a rolling window reset cannot be cured by sleeping.
            if "request too large" in msg.lower() and "used " not in msg.lower() and "try again in" not in msg.lower():
                raise GroqQuotaExhaustedError(
                    f"Groq request exceeded model TPM ceiling: {msg}",
                    retry_after_seconds=retry_after,
                    is_daily_limit=False,
                ) from exc

            if attempt >= max_attempts - 1:
                _record_cooldown(model_name, retry_after, False, "Groq rate limit reached (HTTP 429)")
                fb_res = await _try_authorized_fallback(agent, prompt, model_name)
                if fb_res is not None:
                    return fb_res
                wait_hint = f" Retry-After: {retry_after}s." if retry_after else ""
                raise GroqQuotaExhaustedError(
                    f"Groq rate limit reached (HTTP 429) after {max_attempts} attempts.{wait_hint} "
                    "Wait briefly before retrying; no AI output was fabricated.",
                    retry_after_seconds=retry_after,
                    is_daily_limit=False,
                ) from exc

            wait_s = min(45.0, float(retry_after) + 1.0) if retry_after is not None else float(10 * (attempt + 1))
            await asyncio.sleep(wait_s)
    if last_exc:
        raise last_exc


@dataclass
class WorkflowResult:
    collaboration_backend: str
    band_room_id: str | None
    root_cause_summary: str
    confidence_score: float
    confidence_explanation: str
    uncertainty_notes: str
    evidence_json: list[dict[str, Any]]
    recommended_steps_json: list[dict[str, Any]]
    recalled_memories_json: list[dict[str, Any]]
    hindsight_reflection: str
    critic_verdict_json: dict[str, Any]
    final_report_markdown: str
    events: list[AgentStepRecord]


async def run_five_agent_workflow(
    incident: Incident,
    *,
    mode: str,
    use_band: bool = False,
) -> WorkflowResult:
    """Execute the 5-agent investigation pipeline for Mode A (no memory) or Mode B (with Hindsight)."""
    settings = get_settings()
    band_room_id: str | None = None
    transport = "pydantic_ai_groq"
    collaboration_backend = "pydantic_ai_groq"

    if use_band:
        if not settings.band_configured:
            raise RuntimeError(
                "Band AI 5-agent collaboration was requested, but BAND_*_AGENT_ID / BAND_*_API_KEY "
                "credentials are not configured in .env. Register all 5 agents in Band Desktop / Band AI "
                "and populate .env, or uncheck 'Use Band AI Room' to run via local PydanticAI+Groq pipeline."
            )
        from app.agents.band_bridge import BandRoomBridge

        bridge = BandRoomBridge()
        band_room_id = await bridge.create_incident_room(
            incident_code=incident.incident_code,
            title=incident.title,
        )
        transport = "band_ai_room"
        collaboration_backend = "band_ai_room"

    events: list[AgentStepRecord] = []
    step_num = 1

    async def record_event(
        *,
        role: str,
        display_name: str,
        target: str | None,
        event_type: str,
        summary: str,
        payload: dict[str, Any],
        step_transport: str = transport,
    ) -> None:
        nonlocal step_num
        band_msg_id: str | None = None
        if use_band and band_room_id:
            from app.agents.band_bridge import BandRoomBridge

            bridge = BandRoomBridge()
            mention = f"@{target} " if target else ""
            target_role_map = {
                "incident-commander": "incident_commander",
                "memory-retriever": "memory_retriever",
                "root-cause-analyst": "root_cause_analyst",
                "critic-verifier": "critic_verifier",
                "resolution-reporter": "resolution_reporter",
            }
            band_msg_id = await bridge.post_agent_handoff(
                agent_role=role,
                room_id=band_room_id,
                message=f"[{display_name}] {mention}{summary}",
                target_agent_role=target_role_map.get(target or ""),
            )
        events.append(
            AgentStepRecord(
                step_order=step_num,
                agent_role=role,
                agent_display_name=display_name,
                target_agent=target,
                event_type=event_type,
                transport=step_transport,
                summary=summary,
                payload_json=payload,
                band_message_id=band_msg_id,
            )
        )
        step_num += 1

    incident_header = (
        f"Incident: {incident.incident_code} | {incident.title[:120]}\n"
        f"Service: {incident.service_name} ({incident.environment}) | {incident.category}/{incident.severity}\n"
        f"Sig: {(incident.error_signature or '')[:180]}"
    )

    # 1. Agent 1: Incident Commander
    commander = build_commander_agent()
    commander_prompt = (
        f"Triage:\n{incident_header}\n"
        f"Desc: {(incident.description or '')[:240]}\n"
        f"Logs:\n{_compact_logs(incident.raw_logs, 950)}"
    )
    cmd_res = await _run_agent_with_rate_limit_retry(commander, commander_prompt)
    triage: CommanderTriage = cmd_res.output
    await record_event(
        role="incident_commander",
        display_name="Agent 1: Incident Commander",
        target="memory-retriever",
        event_type="handoff",
        summary=triage.handoff_message_to_memory_agent,
        payload=triage.model_dump(),
    )

    # 2. Agent 2: Memory Retrieval Agent (Hindsight)
    recalled_dicts: list[dict[str, Any]] = []
    reflection_text = ""
    if mode == "with_memory":
        hindsight = HindsightService()
        try:
            recalled_items = await hindsight.recall_incidents(
                query=f"{incident.service_name} {triage.memory_search_query} {incident.error_signature}",
                limit=3,
            )
            recalled_dicts = [m.model_dump() for m in recalled_items]
            if recalled_items:
                try:
                    reflection_text = await hindsight.reflect_on_incidents(
                        query=(
                            f"Recurring root causes and verified fixes for {incident.service_name}: "
                            f"{(incident.error_signature or incident.title)[:160]}"
                        )
                    )
                except HindsightUnavailableError as exc:
                    reflection_text = f"Reflection skipped ({exc}); using {len(recalled_dicts)} recalled records directly."
                bundle = MemoryRetrievalBundle(
                    hindsight_status="recalled",
                    search_query_used=triage.memory_search_query,
                    recalled_count=len(recalled_dicts),
                    historical_matches=recalled_dicts,
                    reflection_summary=reflection_text,
                    handoff_message_to_analyst=(
                        f"Retrieved {len(recalled_dicts)} historical Hindsight record(s) and synthesized reflection."
                    ),
                )
            else:
                bundle = MemoryRetrievalBundle(
                    hindsight_status="no_matches",
                    search_query_used=triage.memory_search_query,
                    recalled_count=0,
                    historical_matches=[],
                    reflection_summary="No historical incidents matched in Hindsight memory bank.",
                    handoff_message_to_analyst="No historical precedent found in Hindsight; analyze from raw logs only.",
                )
        except HindsightUnavailableError as exc:
            bundle = MemoryRetrievalBundle(
                hindsight_status="unavailable",
                search_query_used=triage.memory_search_query,
                recalled_count=0,
                historical_matches=[],
                reflection_summary=str(exc),
                handoff_message_to_analyst=f"Hindsight unavailable ({exc}); proceeding without historical matches.",
            )
    else:
        bundle = MemoryRetrievalBundle(
            hindsight_status="skipped_mode_a",
            search_query_used=triage.memory_search_query,
            recalled_count=0,
            historical_matches=[],
            reflection_summary="Mode A (Without Hindsight Memory) active — historical recall intentionally disabled.",
            handoff_message_to_analyst="Mode A baseline: analyze strictly from current logs without Hindsight.",
        )

    await record_event(
        role="memory_retriever",
        display_name="Agent 2: Memory Retrieval Agent",
        target="root-cause-analyst",
        event_type="memory_recall",
        summary=bundle.handoff_message_to_analyst,
        payload={
            "hindsight_status": bundle.hindsight_status,
            "recalled_count": bundle.recalled_count,
            "reflection_summary": bundle.reflection_summary,
        },
        step_transport="hindsight_client" if mode == "with_memory" else transport,
    )

    # 3. Agent 3: Root Cause Analyst
    analyst = build_analyst_agent()
    concise_memories = _compact_memories(recalled_dicts, max_items=3, max_chars=260)
    triage_compact = json.dumps(
        {
            "domain": triage.suspected_domain,
            "signals": triage.key_log_signals[:5],
        }
    )
    memory_block = (
        f"Hindsight={bundle.hindsight_status}({bundle.recalled_count})\n"
        f"Memories={json.dumps(concise_memories)}\n"
        f"Reflect={(bundle.reflection_summary or '')[:350]}"
    )
    analyst_res = await _run_agent_with_rate_limit_retry(
        analyst,
        f"{incident_header}\n"
        f"Logs:\n{_compact_logs(incident.raw_logs, 850)}\n"
        f"Triage={triage_compact}\n"
        f"{memory_block}",
    )
    draft: RootCauseDraft = analyst_res.output
    await record_event(
        role="root_cause_analyst",
        display_name="Agent 3: Root Cause Analyst",
        target="critic-verifier",
        event_type="hypothesis",
        summary=draft.handoff_message_to_critic or f"Drafted RCA ({round(draft.confidence_score * 100)}% confidence).",
        payload=draft.model_dump(),
    )

    # 4. Agent 4: Critic & Verification Agent (with up to 1 revision loop)
    critic = build_critic_agent()
    critic_memories = _compact_memories(recalled_dicts, max_items=3, max_chars=220)
    draft_for_critic = json.dumps(draft.model_dump(exclude={"handoff_message_to_critic", "confidence_explanation"}))
    critic_res = await _run_agent_with_rate_limit_retry(
        critic,
        f"Verify draft.\n"
        f"{incident_header}\n"
        f"Logs:\n{_compact_logs(incident.raw_logs, 550)}\n"
        f"Memories={json.dumps(critic_memories)}\n"
        f"Draft={draft_for_critic}",
    )
    verdict: CriticVerification = critic_res.output
    revised_by_analyst = False

    if not verdict.approved_for_reporting:
        await record_event(
            role="critic_verifier",
            display_name="Agent 4: Critic & Verification Agent",
            target="root-cause-analyst",
            event_type="critique",
            summary=f"Challenged draft: {verdict.verification_notes}",
            payload=verdict.model_dump(),
        )
        critic_feedback_compact = json.dumps(
            {
                "challenges": verdict.challenges_raised[:4],
                "unsupported": verdict.unsupported_claims_flagged[:4],
                "notes": verdict.verification_notes[:250],
            }
        )
        prev_draft_compact = json.dumps(
            draft.model_dump(include={"primary_root_cause", "evidence", "confidence_score", "recommended_steps"})
        )
        revised_res = await _run_agent_with_rate_limit_retry(
            analyst,
            f"Revise draft for Critic.\n"
            f"{incident_header}\n"
            f"Logs:\n{_compact_logs(incident.raw_logs, 550)}\n"
            f"Critic={critic_feedback_compact}\n"
            f"PrevDraft={prev_draft_compact}\n"
            f"Memories={json.dumps(critic_memories)}",
        )
        draft = revised_res.output
        revised_by_analyst = True
        await record_event(
            role="root_cause_analyst",
            display_name="Agent 3: Root Cause Analyst (Revision)",
            target="critic-verifier",
            event_type="hypothesis",
            summary="Submitted revised root cause analysis addressing Critic challenges.",
            payload=draft.model_dump(),
        )

    await record_event(
        role="critic_verifier",
        display_name="Agent 4: Critic & Verification Agent",
        target="resolution-reporter",
        event_type="critique",
        summary=verdict.handoff_message or verdict.verification_notes,
        payload={**verdict.model_dump(), "revised_by_analyst": revised_by_analyst},
    )

    # 5. Agent 5: Resolution & Reporting Agent
    reporter = build_reporter_agent()
    draft_for_report = json.dumps(draft.model_dump(exclude={"recommended_steps", "handoff_message_to_critic"}))
    critic_for_report = json.dumps(
        {
            "approved": verdict.approved_for_reporting,
            "confidence": verdict.adjusted_confidence_score,
            "notes": verdict.verification_notes[:240],
        }
    )
    report_res = await _run_agent_with_rate_limit_retry(
        reporter,
        f"Concise Markdown report (<=180 words).\n"
        f"Mode={mode} | Matches={len(recalled_dicts)}\n"
        f"{incident_header}\n"
        f"Draft={draft_for_report}\n"
        f"Critic={critic_for_report}",
    )
    report: FinalResolutionReport = report_res.output
    await record_event(
        role="resolution_reporter",
        display_name="Agent 5: Resolution & Reporting Agent",
        target="incident-commander",
        event_type="final_report",
        summary=report.executive_summary,
        payload={
            "verified_facts": report.verified_facts,
            "hypotheses": report.hypotheses,
            "historical_lessons_applied": report.historical_lessons_applied,
            "human_approval_required_notice": report.human_approval_required_notice,
        },
    )

    final_confidence = min(draft.confidence_score, verdict.adjusted_confidence_score)

    return WorkflowResult(
        collaboration_backend=collaboration_backend,
        band_room_id=band_room_id,
        root_cause_summary=draft.primary_root_cause,
        confidence_score=final_confidence,
        confidence_explanation=draft.confidence_explanation,
        uncertainty_notes=draft.uncertainty_notes,
        evidence_json=[e.model_dump() for e in draft.evidence],
        recommended_steps_json=[s.model_dump() for s in report.recommended_steps or draft.recommended_steps],
        recalled_memories_json=recalled_dicts,
        hindsight_reflection=bundle.reflection_summary,
        critic_verdict_json={**verdict.model_dump(), "revised_by_analyst": revised_by_analyst},
        final_report_markdown=report.report_markdown,
        events=events,
    )
