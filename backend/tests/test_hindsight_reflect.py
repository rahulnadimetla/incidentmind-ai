from types import SimpleNamespace
import pytest

from app.services.hindsight_service import (
    HindsightQuotaExhaustedError,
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

    out = await svc.reflect_on_incidents(query="Database   connection timeout payment service")
    assert "settlement_batches" in out
    assert len(calls) == 1
    assert calls[0]["budget"] == "mid"
    assert calls[0]["max_tokens"] == 450
    assert calls[0]["fact_types"] == ["world", "experience"]
    assert calls[0]["exclude_mental_models"] is True
    assert calls[0]["bank_id"] == svc.settings.hindsight_bank_id

    # Identical normalized reflect query hits 30s cache without repeated LLM calls
    out2 = await svc.reflect_on_incidents(query="database connection timeout payment service")
    assert out2 == out
    assert len(calls) == 1

    # Empty string text must stay "" rather than falling back to repr(response)
    clear_hindsight_caches()
    monkeypatch.setattr(svc, "_create_client", lambda: _FakeClient(SimpleNamespace(text="")))
    empty_out = await svc.reflect_on_incidents(query="No matching memories")
    assert empty_out == ""
    clear_hindsight_caches()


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
async def test_reflect_fails_fast_on_tpd_cooldown_and_exponential_backoff_tpm(monkeypatch):
    clear_hindsight_caches()
    attempts = 0
    slept: list[float] = []

    import app.services.hindsight_service as hs_mod
    monkeypatch.setattr(hs_mod.time, "sleep", lambda s: slept.append(s))

    class _TpmClient:
        def reflect(self, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise RuntimeError("HTTP 429 rate_limit_exceeded: Used 6259, Requested 5066. Try again in 3.0s.")
            return SimpleNamespace(text="Recovered synthesis after TPM backoff.")

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(svc, "_create_client", lambda: _TpmClient())
    recovered = await svc.reflect_on_incidents(query="TPM backoff test")
    assert "Recovered synthesis" in recovered
    assert attempts == 3
    assert slept == [8.0, 16.0]

    # TPD fails fast without sleeping and engages cooldown across subsequent calls
    clear_hindsight_caches()
    slept.clear()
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

    monkeypatch.setattr(svc, "_create_client", lambda: _TpdClient())
    with pytest.raises(HindsightQuotaExhaustedError, match="TPD") as exc_info:
        await svc.reflect_on_incidents(query="Timeout query")
    assert attempts == 1
    assert slept == []
    assert exc_info.value.retry_after_seconds == 130
    assert exc_info.value.is_daily_limit is True

    # Cooldown prevents a second reflect attempt from hammering Groq
    with pytest.raises(HindsightQuotaExhaustedError, match="cooldown active"):
        await svc.reflect_on_incidents(query="Another query")
    assert attempts == 1
    clear_hindsight_caches()


@pytest.mark.asyncio
async def test_reflect_configured_fallback_uses_real_recalled_memories_only(monkeypatch):
    clear_hindsight_caches()

    class _Fail429Client:
        def reflect(self, **_kwargs):
            raise RuntimeError("HTTP 429 tokens per day (TPD) exhausted. Try again in 1h0m0s.")

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(svc, "_create_client", lambda: _Fail429Client())

    async def fake_fallback(self, *, query: str, bank_id: str):
        return f"Fallback synthesis from recalled records for {bank_id}: add idx_settlement_status."

    monkeypatch.setattr(HindsightService, "_try_configured_fallback_reflect", fake_fallback)
    out = await svc.reflect_on_incidents(query="settlement timeout")
    assert "idx_settlement_status" in out
    clear_hindsight_caches()


@pytest.mark.asyncio
async def test_memory_reflect_endpoint_distinguishes_synthesis_empty_quota_and_internal_error(client, monkeypatch):
    async def fake_reflect_ok(self, *, query: str, bank_id: str | None = None):
        return f"Verified resolution for '{query}': add idx_settlement_status."

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_ok)
    ok_res = await client.get("/api/v1/memory/reflect", params={"query": "settlement timeout"})
    assert ok_res.status_code == 200
    body_ok = ok_res.json()
    assert body_ok["available"] is True
    assert body_ok["error"] is None
    assert body_ok["error_type"] is None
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

    async def fake_reflect_quota(self, *, query: str, bank_id: str | None = None):
        raise HindsightQuotaExhaustedError(
            "Hindsight reflect rate limited (HTTP 429)",
            retry_after_seconds=45,
            is_daily_limit=False,
        )

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_quota)
    q_res = await client.get("/api/v1/memory/reflect", params={"query": "settlement timeout"})
    assert q_res.status_code == 200
    body_q = q_res.json()
    assert body_q["available"] is False
    assert body_q["error_type"] == "quota_exhausted"
    assert body_q["retry_after_seconds"] == 45
    assert body_q["reflection"] is None

    async def fake_reflect_internal(self, *, query: str, bank_id: str | None = None):
        raise ValueError("Unexpected parser bug")

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_internal)
    i_res = await client.get("/api/v1/memory/reflect", params={"query": "settlement timeout"})
    assert i_res.status_code == 200
    body_i = i_res.json()
    assert body_i["available"] is False
    assert body_i["error_type"] == "internal_error"
    assert "Internal reflect error" in body_i["error"]
    assert body_i["reflection"] is None
