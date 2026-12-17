import os

import pytest

from app.services.hindsight_service import HindsightService


@pytest.mark.asyncio
async def test_hindsight_live_retain_recall_reflect():
    """Live integration test against Hindsight server. Run with HINDSIGHT_LIVE_TEST=1."""
    if os.getenv("HINDSIGHT_LIVE_TEST") != "1":
        pytest.skip("Set HINDSIGHT_LIVE_TEST=1 with a running Hindsight server to execute live memory test.")

    service = HindsightService()
    ok, err = await service.check_health()
    assert ok, f"Hindsight server not reachable: {err}"

    res = await service.retain_verified_resolution(
        incident_id="live-test-001",
        incident_code="INC-TEST-001",
        title="Database Connection Pool Exhaustion",
        service_name="Payment Service",
        category="database",
        severity="critical",
        error_signature="HikariPool-1 - Database connection pool exhausted.",
        actual_root_cause="Unindexed settlement_batches query held JDBC connections for >28s.",
        actual_resolution_steps="Added index idx_settlement_status and set Hikari idleTimeout=30000ms.",
        outcome_notes="Verified in live Hindsight integration test.",
        engineer_name="Test Engineer",
    )
    assert res["retained"] is True

    recalled = await service.recall_incidents(query="Database connection timeout payment service")
    assert len(recalled) >= 1

    reflection = await service.reflect_on_incidents(
        query="What caused database connection timeouts in Payment Service and how was it fixed?"
    )
    assert len(reflection.strip()) > 0
