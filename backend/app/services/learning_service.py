from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.models import Incident, Investigation, ResolutionFeedback
from app.schemas.schemas import FeedbackCreate
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


async def submit_resolution_feedback(
    db: AsyncSession,
    *,
    investigation_id: str,
    payload: FeedbackCreate,
) -> ResolutionFeedback:
    inv_res = await db.execute(select(Investigation).where(Investigation.id == investigation_id))
    investigation = inv_res.scalar_one_or_none()
    if investigation is None:
        raise ValueError("Investigation not found")

    inc_res = await db.execute(select(Incident).where(Incident.id == investigation.incident_id))
    incident = inc_res.scalar_one_or_none()
    if incident is None:
        raise ValueError("Incident not found")

    settings = get_settings()
    retained = False
    retain_error: str | None = None
    retained_at: datetime | None = None
    bank_id: str | None = None

    # Critical safety & learning rule:
    # ONLY verified approvals/modifications are stored as confirmed resolutions in Hindsight.
    # Rejected AI recommendations are NEVER retained as confirmed solutions.
    if payload.decision in ("approved", "modified"):
        hindsight = HindsightService()
        try:
            res = await hindsight.retain_verified_resolution(
                incident_id=incident.id,
                incident_code=incident.incident_code,
                title=incident.title,
                service_name=incident.service_name,
                category=incident.category,
                severity=incident.severity,
                error_signature=incident.error_signature,
                actual_root_cause=payload.actual_root_cause,
                actual_resolution_steps=payload.actual_resolution_steps,
                outcome_notes=payload.outcome_notes,
                engineer_name=payload.engineer_name,
            )
            retained = bool(res.get("retained"))
            bank_id = res.get("bank_id", settings.hindsight_bank_id)
            retained_at = datetime.now(timezone.utc)
        except HindsightUnavailableError as exc:
            retain_error = str(exc)

        incident.status = "resolved"
        if incident.resolved_at is None:
            incident.resolved_at = datetime.now(timezone.utc)
    else:
        # Rejected recommendation keeps incident open for further investigation.
        incident.status = "investigating"
        incident.resolved_at = None

    feedback = ResolutionFeedback(
        incident_id=incident.id,
        investigation_id=investigation.id,
        engineer_name=payload.engineer_name,
        decision=payload.decision,
        actual_root_cause=payload.actual_root_cause,
        actual_resolution_steps=payload.actual_resolution_steps,
        outcome_notes=payload.outcome_notes,
        retained_in_hindsight=retained,
        hindsight_bank_id=bank_id,
        hindsight_retain_error=retain_error,
        hindsight_retained_at=retained_at,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    return feedback
