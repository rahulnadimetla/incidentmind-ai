import pytest

from app.models.models import Incident, Investigation
from app.services.hindsight_service import HindsightService


@pytest.mark.asyncio
async def test_learning_gate_retains_only_approved_resolutions(test_app, client, monkeypatch):
    _, session_maker = test_app
    retained_calls: list[dict] = []

    async def fake_retain(self, **kwargs):
        retained_calls.append(kwargs)
        return {"retained": True, "bank_id": "incidentmind-org", "raw": "ok"}

    monkeypatch.setattr(HindsightService, "retain_verified_resolution", fake_retain)

    async with session_maker() as db:
        inc = Incident(
            incident_code="INC-2026-001",
            title="Database Connection Pool Exhaustion",
            service_name="Payment Service",
            category="database",
            severity="critical",
            status="awaiting_approval",
            raw_logs="ERROR Database connection pool exhausted.",
            error_signature="ERROR Database connection pool exhausted.",
        )
        db.add(inc)
        await db.flush()
        inv = Investigation(
            incident_id=inc.id,
            mode="with_memory",
            status="completed",
            root_cause_summary="HikariPool exhausted by long-running settlement transaction.",
            confidence_score=0.78,
        )
        db.add(inv)
        await db.commit()
        inv_id = inv.id
        inc_id = inc.id

    # 1. Rejected decision MUST NOT write to Hindsight
    reject_res = await client.post(
        f"/api/v1/investigations/{inv_id}/feedback",
        json={
            "engineer_name": "Priya",
            "decision": "rejected",
            "actual_root_cause": "Not pool size; external gateway DNS timeout.",
            "actual_resolution_steps": "Investigating DNS resolver.",
            "outcome_notes": "Hypothesis did not match metrics.",
        },
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["retained_in_hindsight"] is False
    assert len(retained_calls) == 0

    # 2. Approved decision MUST write to Hindsight and mark incident resolved
    approve_res = await client.post(
        f"/api/v1/investigations/{inv_id}/feedback",
        json={
            "engineer_name": "Priya",
            "decision": "approved",
            "actual_root_cause": "Unindexed query on settlement_batches held Hikari connections.",
            "actual_resolution_steps": "Added index idx_settlement_status and set idleTimeout=30s.",
            "outcome_notes": "Verified recovery in production.",
        },
    )
    assert approve_res.status_code == 200
    fb = approve_res.json()
    assert fb["retained_in_hindsight"] is True
    assert len(retained_calls) == 1
    assert retained_calls[0]["incident_code"] == "INC-2026-001"

    detail_res = await client.get(f"/api/v1/incidents/{inc_id}")
    assert detail_res.json()["status"] == "resolved"
