import pytest

from app.services.hindsight_service import HindsightService, HindsightUnavailableError


@pytest.mark.asyncio
async def test_incident_not_found_and_status_transitions(client):
    missing = await client.get("/api/v1/incidents/non-existent-id")
    assert missing.status_code == 404

    created = await client.post(
        "/api/v1/incidents",
        json={
            "title": "API Gateway 502 Spike",
            "service_name": "Gateway Service",
            "severity": "high",
            "category": "network",
            "raw_logs": "ERROR upstream prematurely closed connection",
        },
    )
    assert created.status_code == 201
    inc_id = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/incidents/{inc_id}/status",
        json={"status": "resolved"},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "resolved"
    assert patched.json()["resolved_at"] is not None


@pytest.mark.asyncio
async def test_memory_endpoints_handle_unavailable_hindsight_gracefully(client, monkeypatch):
    async def fail_recall(self, **_kwargs):
        raise HindsightUnavailableError("Connection refused at http://localhost:8888")

    async def fail_reflect(self, **_kwargs):
        raise HindsightUnavailableError("Connection refused at http://localhost:8888")

    monkeypatch.setattr(HindsightService, "recall_incidents", fail_recall)
    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fail_reflect)

    rec = await client.get("/api/v1/memory/recall?query=database")
    assert rec.status_code == 200
    assert rec.json()["available"] is False
    assert rec.json()["results"] == []

    ref = await client.get("/api/v1/memory/reflect?query=database")
    assert ref.status_code == 200
    assert ref.json()["available"] is False
    assert ref.json()["reflection"] is None
