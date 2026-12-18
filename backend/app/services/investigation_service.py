from datetime import datetime, timezone
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.workflow import run_five_agent_workflow
from app.models.models import AgentEvent, Incident, Investigation
from app.schemas.schemas import ComparisonOut, InvestigationOut
from app.services import incident_service


async def run_and_persist_investigation(
    db: AsyncSession,
    *,
    incident: Incident,
    mode: str,
    use_band: bool = False,
) -> Investigation:
    started = time.perf_counter()
    incident.status = "investigating"
    await db.commit()

    investigation = Investigation(
        incident_id=incident.id,
        mode=mode,
        status="running",
    )
    db.add(investigation)
    await db.commit()
    await db.refresh(investigation)

    try:
        result = await run_five_agent_workflow(incident, mode=mode, use_band=use_band)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        investigation.collaboration_backend = result.collaboration_backend
        investigation.band_room_id = result.band_room_id
        investigation.status = "completed"
        investigation.root_cause_summary = result.root_cause_summary
        investigation.confidence_score = result.confidence_score
        investigation.confidence_explanation = result.confidence_explanation
        investigation.uncertainty_notes = result.uncertainty_notes
        investigation.evidence_json = result.evidence_json
        investigation.recommended_steps_json = result.recommended_steps_json
        investigation.recalled_memories_json = result.recalled_memories_json
        investigation.hindsight_reflection = result.hindsight_reflection
        investigation.critic_verdict_json = result.critic_verdict_json
        investigation.final_report_markdown = result.final_report_markdown
        investigation.duration_ms = elapsed_ms
        investigation.completed_at = datetime.now(timezone.utc)

        for ev in result.events:
            db.add(
                AgentEvent(
                    investigation_id=investigation.id,
                    step_order=ev.step_order,
                    agent_role=ev.agent_role,
                    agent_display_name=ev.agent_display_name,
                    target_agent=ev.target_agent,
                    event_type=ev.event_type,
                    transport=ev.transport,
                    band_message_id=ev.band_message_id,
                    summary=ev.summary,
                    payload_json=ev.payload_json,
                )
            )

        await db.commit()
        await incident_service.sync_authoritative_incident_status(db, incident)
    except Exception as exc:
        investigation.status = "failed"
        investigation.error_message = str(exc)
        investigation.duration_ms = int((time.perf_counter() - started) * 1000)
        investigation.completed_at = datetime.now(timezone.utc)
        await db.commit()
        await incident_service.sync_authoritative_incident_status(db, incident)
        raise

    return await get_investigation_by_id(db, investigation.id)  # type: ignore[return-value]


async def get_investigation_by_id(db: AsyncSession, investigation_id: str) -> Investigation | None:
    stmt = (
        select(Investigation)
        .where(Investigation.id == investigation_id)
        .options(selectinload(Investigation.agent_events))
    )
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def list_all_investigations(db: AsyncSession) -> list[Investigation]:
    stmt = (
        select(Investigation)
        .options(selectinload(Investigation.agent_events))
        .order_by(Investigation.created_at.desc())
        .limit(50)
    )
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def run_memory_comparison(
    db: AsyncSession,
    *,
    incident: Incident,
    use_band: bool = False,
) -> ComparisonOut:
    incident_id = incident.id
    incident_code = incident.incident_code
    mode_a = await run_and_persist_investigation(
        db, incident=incident, mode="without_memory", use_band=False
    )
    mode_a_out = InvestigationOut.model_validate(mode_a)
    mode_b = await run_and_persist_investigation(
        db, incident=incident, mode="with_memory", use_band=use_band
    )
    mode_b_out = InvestigationOut.model_validate(mode_b)

    delta = round(mode_b_out.confidence_score - mode_a_out.confidence_score, 4)
    matches = len(mode_b_out.recalled_memories_json or [])

    differences: list[str] = []
    if matches > 0:
        differences.append(
            f"Mode B retrieved {matches} verified historical incident record(s) from Hindsight; Mode A had 0."
        )
    else:
        differences.append(
            "Hindsight returned 0 historical matches for this query, so both modes reasoned solely from current logs."
        )

    if delta > 0:
        differences.append(
            f"Confidence increased by +{round(delta * 100, 1)}% in Mode B due to historical corroboration."
        )
    elif delta < 0:
        differences.append(
            f"Confidence adjusted by {round(delta * 100, 1)}% in Mode B after Critic & historical verification."
        )
    else:
        differences.append("Confidence score remained equal between Mode A and Mode B.")

    steps_a = {s.get("action", "") for s in (mode_a_out.recommended_steps_json or [])}
    steps_b = {s.get("action", "") for s in (mode_b_out.recommended_steps_json or [])}
    unique_b = [s for s in steps_b if s and s not in steps_a]
    if unique_b:
        differences.append(
            f"Mode B added {len(unique_b)} experience-informed remediation step(s) not present in Mode A."
        )

    return ComparisonOut(
        incident_id=incident_id,
        incident_code=incident_code,
        without_memory=mode_a_out,
        with_memory=mode_b_out,
        confidence_delta=delta,
        historical_matches_count=matches,
        differences_summary=differences,
    )
