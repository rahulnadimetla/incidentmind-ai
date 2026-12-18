from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.models import Incident, Investigation, ResolutionFeedback
from app.schemas.schemas import FeedbackCreate
from app.services import incident_service
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


class FeedbackValidationError(ValueError):
    pass


_PLACEHOLDER_INPUTS = {"tbd", "n/a", "na", "none", "unknown", "pending", "todo", "same"}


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

    if investigation.status != "completed":
        raise FeedbackValidationError(
            "Only completed investigations can be verified or retained in Hindsight."
        )

    actual_root_cause = (payload.actual_root_cause or "").strip()
    actual_resolution_steps = (payload.actual_resolution_steps or "").strip()
    engineer_name = (payload.engineer_name or "").strip()
    if (
        len(actual_root_cause) < 5
        or len(actual_resolution_steps) < 5
        or len(engineer_name) < 2
        or actual_root_cause.lower() in _PLACEHOLDER_INPUTS
        or actual_resolution_steps.lower() in _PLACEHOLDER_INPUTS
    ):
        raise FeedbackValidationError(
            "Engineer name, verified root cause, and resolution steps must contain non-empty details."
        )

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
                actual_root_cause=actual_root_cause,
                actual_resolution_steps=actual_resolution_steps,
                outcome_notes=(payload.outcome_notes or "").strip(),
                engineer_name=engineer_name,
            )
            retained = bool(res.get("retained"))
            bank_id = res.get("bank_id", settings.hindsight_bank_id)
            retained_at = datetime.now(timezone.utc)
        except HindsightUnavailableError as exc:
            retain_error = str(exc)

    feedback = ResolutionFeedback(
        incident_id=incident.id,
        investigation_id=investigation.id,
        engineer_name=engineer_name,
        decision=payload.decision,
        actual_root_cause=actual_root_cause,
        actual_resolution_steps=actual_resolution_steps,
        outcome_notes=(payload.outcome_notes or "").strip(),
        retained_in_hindsight=retained,
        hindsight_bank_id=bank_id,
        hindsight_retain_error=retain_error,
        hindsight_retained_at=retained_at,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    await incident_service.sync_authoritative_incident_status(db, incident)
    return feedback
