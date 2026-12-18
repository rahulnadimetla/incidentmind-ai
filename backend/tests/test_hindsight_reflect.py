from types import SimpleNamespace
import pytest

from app.services.hindsight_service import (
    HindsightService,
    HindsightUnavailableError,
    clear_hindsight_caches,
)


@pytest.mark.asyncio
async def test_reflect_uses_mid_budget_all_fact_types_and_parses_empty_text(monkeypatch):
    clear_hindsight_caches()
    calls: list[dict] = []

    class _FakeClient:
        def __init__(self, reply):
            self._reply = reply

        def reflect(self, **kwargs):
            calls.append(kwargs)
            return self._reply

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(
        svc,
        "_create_client",
        lambda: _FakeClient(SimpleNamespace(text="**Recurring root cause:** Unindexed settlement_batches query.")),
    )

    out = await svc.reflect_on_incidents(query="Database connection timeout payment service")
    assert "settlement_batches" in out
    assert len(calls) == 1
    assert calls[0]["budget"] == "mid"
    assert calls[0]["max_tokens"] == 600
    assert calls[0]["fact_types"] == ["world", "experience", "observation"]
    assert calls[0]["bank_id"] == svc.settings.hindsight_bank_id

    # Empty string text must stay "" rather than falling back to repr(response)
    monkeypatch.setattr(svc, "_create_client", lambda: _FakeClient(SimpleNamespace(text="")))
    empty_out = await svc.reflect_on_incidents(query="No matching memories")
    assert empty_out == ""


@pytest.mark.asyncio
async def test_recall_limits_dedups_caches_and_retain_prevents_duplicates(monkeypatch):
    clear_hindsight_caches()
    recall_calls = 0
    retain_calls: list[dict] = []

    class _FakeClient:
        def recall(self, **_kwargs):
            nonlocal recall_calls
            recall_calls += 1
            return SimpleNamespace(
                results=[
                    {"id": "m1", "type": "experience", "text": "Unindexed settlement_batches query", "score": 0.95},
                    {"id": "m2", "type": "experience", "text": "Unindexed   settlement_batches query", "score": 0.91},
                    {"id": "m3", "type": "world", "text": "Hikari pool exhaustion on 50 connections", "score": 0.88},
                    {"id": "m4", "type": "observation", "text": "idx_settlement_status resolved latency", "score": 0.85},
                    {"id": "m5", "type": "world", "text": "Fourth unique item beyond limit=3", "score": 0.70},
                ]
            )

        def retain(self, **kwargs):
            retain_calls.append(kwargs)
            return SimpleNamespace(success=True)

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(svc, "_create_client", lambda: _FakeClient())

    first = await svc.recall_incidents(query="  Database connection   timeout  ")
    second = await svc.recall_incidents(query="database connection timeout")
    assert recall_calls == 1
    assert len(first) == 3
    assert [m.text for m in first] == [
        "Unindexed settlement_batches query",
        "Hikari pool exhaustion on 50 connections",
        "idx_settlement_status resolved latency",
    ]
    assert len(second) == 3

    retain_kwargs = dict(
        incident_id="inc-1",
        incident_code="INC-2026-001",
        title="DB Pool Exhaustion",
        service_name="Payment Service",
        category="database",
        severity="critical",
        error_signature="HikariPool-1 timeout",
        actual_root_cause="Unindexed settlement_batches query",
        actual_resolution_steps="Added idx_settlement_status",
        outcome_notes="Latency resolved",
        engineer_name="SRE",
    )
    res1 = await svc.retain_verified_resolution(**retain_kwargs)
    res2 = await svc.retain_verified_resolution(**retain_kwargs)
    assert res1["deduplicated"] is False
    assert res2["deduplicated"] is True
    assert len(retain_calls) == 1
    assert retain_calls[0]["document_id"].startswith("inc-2026-001-")

    # Retaining invalidates recall cache so next recall fetches fresh results
    await svc.recall_incidents(query="database connection timeout")
    assert recall_calls == 2
    clear_hindsight_caches()


@pytest.mark.asyncio
async def test_reflect_fails_fast_on_tpd_without_sleeping(monkeypatch):
    attempts = 0

    class _TpdClient:
        def reflect(self, **_kwargs):
            nonlocal attempts
            attempts += 1
            raise RuntimeError(
                "HTTP 429 rate_limit_exceeded: tokens per day (TPD) Limit 200000, Used 200000. Try again in 2m10s."
            )

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(svc, "_create_client", lambda: _TpdClient())

    with pytest.raises(HindsightUnavailableError, match="TPD"):
        await svc.reflect_on_incidents(query="Timeout query")
    assert attempts == 1


@pytest.mark.asyncio
async def test_memory_reflect_endpoint_distinguishes_synthesis_empty_and_error(client, monkeypatch):
    async def fake_reflect_ok(self, *, query: str, bank_id: str | None = None):
        return f"Verified resolution for '{query}': add idx_settlement_status."

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_ok)
    ok_res = await client.get("/api/v1/memory/reflect", params={"query": "settlement timeout"})
    assert ok_res.status_code == 200
    body_ok = ok_res.json()
    assert body_ok["available"] is True
    assert body_ok["error"] is None
    assert "idx_settlement_status" in body_ok["reflection"]

    async def fake_reflect_empty(self, *, query: str, bank_id: str | None = None):
        return ""

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_empty)
    empty_res = await client.get("/api/v1/memory/reflect", params={"query": "unknown service"})
    assert empty_res.status_code == 200
    body_empty = empty_res.json()
    assert body_empty["available"] is True
    assert body_empty["error"] is None
    assert body_empty["reflection"] == ""

    async def fake_reflect_err(self, *, query: str, bank_id: str | None = None):
        raise HindsightUnavailableError("Hindsight reflect failed: HTTP 429 quota exceeded")

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_err)
    err_res = await client.get("/api/v1/memory/reflect", params={"query": "settlement timeout"})
    assert err_res.status_code == 200
    body_err = err_res.json()
    assert body_err["available"] is False
    assert "HTTP 429 quota exceeded" in body_err["error"]
    assert body_err["reflection"] is None
