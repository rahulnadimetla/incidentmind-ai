import pytest


@pytest.mark.asyncio
async def test_health_endpoint_reports_real_status(client):
    res = await client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["database_connected"] is True
    assert "hindsight_reachable" in body
    assert "band_configured" in body
    assert "groq_configured" in body


@pytest.mark.asyncio
async def test_band_mode_fails_honestly_when_credentials_missing(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "band_commander_agent_id", "")

    inc_res = await client.post(
        "/api/v1/incidents",
        json={
            "title": "Test Band Missing Creds",
            "service_name": "Payment Service",
            "severity": "high",
            "raw_logs": "ERROR timeout",
        },
    )
    inc_id = inc_res.json()["id"]

    inv_res = await client.post(
        f"/api/v1/investigations/incidents/{inc_id}/investigate?mode=with_memory&use_band=true"
    )
    assert inv_res.status_code == 400
    assert "Band AI" in inv_res.json()["detail"]
