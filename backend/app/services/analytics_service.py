from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import Incident, Investigation, ResolutionFeedback
from app.schemas.schemas import IncidentOut, OverviewAnalyticsOut


async def get_overview_analytics(db: AsyncSession) -> OverviewAnalyticsOut:
    incidents_res = await db.execute(select(Incident).order_by(Incident.created_at.desc()))
    incidents = list(incidents_res.scalars().all())

    total = len(incidents)
    critical = sum(1 for i in incidents if i.severity == "critical")
    open_count = sum(1 for i in incidents if i.status in ("open", "investigating"))
    resolved = sum(1 for i in incidents if i.status in ("resolved", "closed"))
    awaiting = sum(1 for i in incidents if i.status == "awaiting_approval")

    learned_res = await db.execute(
        select(func.count(ResolutionFeedback.id)).where(ResolutionFeedback.retained_in_hindsight.is_(True))
    )
    verified_learnings_count = learned_res.scalar_one() or 0

    sev_counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    cat_counts: dict[str, int] = {}
    for inc in incidents:
        sev_counts[inc.severity] = sev_counts.get(inc.severity, 0) + 1
        cat_counts[inc.category] = cat_counts.get(inc.category, 0) + 1

    severity_breakdown = [{"name": k.capitalize(), "count": v, "key": k} for k, v in sev_counts.items()]
    category_breakdown = [{"name": k, "count": v} for k, v in sorted(cat_counts.items(), key=lambda x: -x[1])]

    inv_res = await db.execute(
        select(Investigation, Incident.incident_code, Incident.title)
        .join(Incident, Investigation.incident_id == Incident.id)
        .where(Investigation.status == "completed")
        .order_by(Investigation.created_at.desc())
        .limit(20)
    )
    by_incident: dict[str, dict] = {}
    for inv, code, title in inv_res.all():
        entry = by_incident.setdefault(
            inv.incident_id,
            {"incident_code": code, "title": title[:28], "without_memory": None, "with_memory": None},
        )
        if inv.mode == "without_memory" and entry["without_memory"] is None:
            entry["without_memory"] = round(inv.confidence_score * 100, 1)
        elif inv.mode == "with_memory" and entry["with_memory"] is None:
            entry["with_memory"] = round(inv.confidence_score * 100, 1)

    confidence_comparison = [
        {
            "incident": v["incident_code"],
            "without_memory": v["without_memory"] or 0,
            "with_memory": v["with_memory"] or 0,
        }
        for v in by_incident.values()
        if v["without_memory"] is not None or v["with_memory"] is not None
    ][:8]

    return OverviewAnalyticsOut(
        total_incidents=total,
        critical_incidents=critical,
        open_incidents=open_count,
        resolved_incidents=resolved,
        awaiting_approval_incidents=awaiting,
        verified_learnings_count=verified_learnings_count,
        severity_breakdown=severity_breakdown,
        category_breakdown=category_breakdown,
        confidence_comparison=confidence_comparison,
        recent_incidents=[IncidentOut.model_validate(i) for i in incidents[:8]],
    )
