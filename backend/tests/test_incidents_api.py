import pytest


@pytest.mark.asyncio
async def test_create_list_and_upload_incident(client):
    payload = {
        "title": "Database Connection Pool Exhaustion",
        "description": "Checkout latency spiked to 30s.",
        "service_name": "Payment Service",
        "environment": "production",
        "category": "database",
        "severity": "critical",
        "raw_logs": "2026-12-15T14:22:02Z ERROR [payment-service] Database connection pool exhausted.",
    }
    create_res = await client.post("/api/v1/incidents", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["incident_code"].startswith("INC-")
    assert created["status"] == "open"
    assert "Database connection pool exhausted" in created["error_signature"]

    list_res = await client.get("/api/v1/incidents?severity=critical")
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 1
    assert items[0]["id"] == created["id"]

    upload_res = await client.post(
        "/api/v1/incidents/upload",
        data={
            "title": "Uploaded Log Incident",
            "service_name": "Auth Service",
            "severity": "high",
            "category": "auth",
        },
        files={"log_file": ("auth.log", b"2026-12-16T10:00:00Z ERROR JWT cache miss storm", "text/plain")},
    )
    assert upload_res.status_code == 201
    assert "JWT cache miss storm" in upload_res.json()["raw_logs"]

    overview_res = await client.get("/api/v1/analytics/overview")
    assert overview_res.status_code == 200
    overview = overview_res.json()
    assert overview["total_incidents"] == 2
    assert overview["critical_incidents"] == 1
