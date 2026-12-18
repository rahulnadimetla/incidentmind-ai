from datetime import datetime, timezone
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.models import Incident, Investigation, ResolutionFeedback
from app.schemas.schemas import IncidentCreate


def extract_error_signature(title: str, raw_logs: str) -> str:
    """Extract a concise, deterministic error signature from logs or fall back to title."""
    for line in raw_logs.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(token in stripped.upper() for token in ("ERROR", "EXCEPTION", "FATAL", "TIMEOUT", "EXHAUSTED")):
            cleaned = re.sub(r"^\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\s*", "", stripped)
            return cleaned[:240]
    return title[:240]


async def _next_incident_code(db: AsyncSession) -> str:
    count_result = await db.execute(select(func.count(Incident.id)))
    total = count_result.scalar_one() or 0
    year = datetime.now(timezone.utc).year
    return f"INC-{year}-{total + 1:03d}"


async def create_incident(db: AsyncSession, payload: IncidentCreate) -> Incident:
    code = await _next_incident_code(db)
    signature = extract_error_signature(payload.title, payload.raw_logs)
    incident = Incident(
        incident_code=code,
        title=payload.title.strip(),
        description=payload.description.strip(),
        service_name=payload.service_name.strip(),
        environment=payload.environment.strip(),
        category=payload.category.strip(),
        severity=payload.severity,
        status="open",
        raw_logs=payload.raw_logs.strip(),
        error_signature=signature,
    )
    db.add(incident)
    await db.commit()
    await db.refresh(incident)
    return incident


async def list_incidents(
    db: AsyncSession,
    status: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    search: str | None = None,
) -> list[Incident]:
    stmt = select(Incident).order_by(Incident.created_at.desc())
    if status:
        stmt = stmt.where(Incident.status == status)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    if category:
        stmt = stmt.where(Incident.category == category)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            (Incident.title.ilike(pattern))
            | (Incident.service_name.ilike(pattern))
            | (Incident.incident_code.ilike(pattern))
            | (Incident.error_signature.ilike(pattern))
        )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_incident_detail(db: AsyncSession, incident_id: str) -> Incident | None:
    stmt = (
        select(Incident)
        .where(Incident.id == incident_id)
        .options(
            selectinload(Incident.investigations).selectinload(Investigation.agent_events),
            selectinload(Incident.feedback_entries),
        )
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def update_incident_status(db: AsyncSession, incident: Incident, status: str) -> Incident:
    incident.status = status
    if status in ("resolved", "closed") and incident.resolved_at is None:
        incident.resolved_at = datetime.now(timezone.utc)
    elif status not in ("resolved", "closed"):
        incident.resolved_at = None
    await db.commit()
    await db.refresh(incident)
    return incident


async def sync_authoritative_incident_status(db: AsyncSession, incident: Incident) -> Incident:
    """Compute and persist the single authoritative status from investigations & engineer feedback."""
    if incident.status == "closed":
        return incident

    fb_rows = (
        await db.execute(
            select(ResolutionFeedback.decision, ResolutionFeedback.created_at)
            .where(ResolutionFeedback.incident_id == incident.id)
            .order_by(ResolutionFeedback.created_at.desc())
        )
    ).all()
    inv_statuses = list(
        (
            await db.execute(
                select(Investigation.status).where(Investigation.incident_id == incident.id)
            )
        )
        .scalars()
        .all()
    )

    if any(dec in ("approved", "modified") for dec, _ in fb_rows):
        target = "resolved"
        if incident.resolved_at is None:
            incident.resolved_at = datetime.now(timezone.utc)
    elif "running" in inv_statuses:
        target = "investigating"
        incident.resolved_at = None
    elif "completed" in inv_statuses:
        target = "awaiting_approval"
        incident.resolved_at = None
    elif any(dec == "rejected" for dec, _ in fb_rows):
        target = "investigating"
        incident.resolved_at = None
    else:
        target = "open"
        incident.resolved_at = None

    incident.status = target
    await db.commit()
    await db.refresh(incident)
    return incident
