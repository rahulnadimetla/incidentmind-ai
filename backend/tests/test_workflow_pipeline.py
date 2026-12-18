import pytest

from app.agents import workflow as wf_module
from app.agents.schemas import (
    CommanderTriage,
    CriticVerification,
    EvidenceClaim,
    FinalResolutionReport,
    RootCauseDraft,
    TroubleshootingAction,
)


class _DummyResult:
    def __init__(self, output):
        self.output = output


class _DummyAgent:
    def __init__(self, outputs):
        self._outputs = list(outputs)

    async def run(self, _prompt: str):
        return _DummyResult(self._outputs.pop(0))


@pytest.mark.asyncio
async def test_five_agent_workflow_critic_revision_and_persistence(client, monkeypatch):
    triage = CommanderTriage(
        incident_summary="Payment DB timeouts",
        suspected_domain="database",
        key_log_signals=["HikariPool-1 exhausted", "Waiting threads: 142"],
        memory_search_query="HikariPool connection pool exhausted Payment Service",
        handoff_message_to_memory_agent="@memory-retriever Search Hindsight for HikariPool exhaustion.",
    )
    initial_draft = RootCauseDraft(
        primary_root_cause="Initial hypothesis without checking lock details",
        alternative_hypotheses=["Network blip"],
        evidence=[
            EvidenceClaim(
                source="current_logs",
                claim="Waiting threads: 142",
                fact_status="observed_fact",
                citation="log:2",
            )
        ],
        confidence_score=0.65,
        confidence_explanation="Initial log signal only",
        uncertainty_notes="Needs lock check",
        recommended_steps=[
            TroubleshootingAction(
                step_number=1,
                action="Inspect pg_stat_activity",
                rationale="Verify long queries",
                requires_human_approval=True,
                risk_level="low",
            )
        ],
        used_historical_memory=False,
        handoff_message_to_critic="@critic-verifier Please review initial draft.",
    )
    revised_draft = RootCauseDraft(
        primary_root_cause="Slow query holding lock on settlement_batches exhausted HikariPool-1.",
        alternative_hypotheses=["Pool max size too small for peak"],
        evidence=initial_draft.evidence,
        confidence_score=0.82,
        confidence_explanation="Supported by slow query warning on settlement_batches.",
        uncertainty_notes="Index status should be verified by engineer.",
        recommended_steps=initial_draft.recommended_steps,
        used_historical_memory=False,
        handoff_message_to_critic="@critic-verifier Revised draft with settlement_batches evidence.",
    )
    critic = CriticVerification(
        approved_for_reporting=False,
        challenges_raised=["Draft omitted settlement_batches slow query log line."],
        unsupported_claims_flagged=[],
        adjusted_confidence_score=0.8,
        verification_notes="Revised draft accepted after adding settlement_batches citation.",
        handoff_message="@resolution-reporter Generate final report with human approval gate.",
    )
    report = FinalResolutionReport(
        executive_summary="HikariPool-1 exhausted due to slow lock on settlement_batches.",
        verified_facts=["Active connections 50/50", "Slow query >28s on settlement_batches"],
        hypotheses=["Missing index on settlement_batches"],
        historical_lessons_applied=[],
        recommended_steps=initial_draft.recommended_steps,
        human_approval_required_notice="Engineer approval required before applying DB changes.",
        report_markdown="# RCA Report\nVerified facts and recommended steps.",
    )

    analyst_agent = _DummyAgent([initial_draft, revised_draft])
    monkeypatch.setattr(wf_module, "build_commander_agent", lambda: _DummyAgent([triage]))
    monkeypatch.setattr(wf_module, "build_analyst_agent", lambda: analyst_agent)
    monkeypatch.setattr(wf_module, "build_critic_agent", lambda: _DummyAgent([critic]))
    monkeypatch.setattr(wf_module, "build_reporter_agent", lambda: _DummyAgent([report]))

    inc_res = await client.post(
        "/api/v1/incidents",
        json={
            "title": "Database Connection Pool Exhaustion",
            "service_name": "Payment Service",
            "severity": "critical",
            "category": "database",
            "raw_logs": "ERROR HikariPool-1 exhausted\nWARN Slow query on settlement_batches",
        },
    )
    inc_id = inc_res.json()["id"]

    inv_res = await client.post(
        f"/api/v1/investigations/incidents/{inc_id}/investigate?mode=without_memory"
    )
    assert inv_res.status_code == 200
    inv = inv_res.json()
    assert inv["status"] == "completed"
    assert inv["confidence_score"] == 0.8
    assert inv["critic_verdict_json"]["revised_by_analyst"] is True
    # Commander + Memory + Analyst + Critic Challenge + Analyst Revision + Critic Pass + Reporter = 7 events
    assert len(inv["agent_events"]) == 7


@pytest.mark.asyncio
async def test_prompt_compaction_and_rate_limit_retry(monkeypatch):
    wf_module.clear_quota_cooldowns()
    noise = "\n".join(f"2026-12-18 INFO heartbeat line {i}" for i in range(60))
    compact = wf_module._compact_logs(f"ERROR line1\n{noise}\nWARN slow_query\nERROR final_line", max_chars=220)
    assert len(compact) <= 220
    assert "ERROR line1" in compact and "ERROR final_line" in compact and "WARN slow_query" in compact

    mems = wf_module._compact_memories(
        [
            {"memory_type": "experience", "occurred_at": "2026-12-17", "score": 0.95, "text": "Duplicate text " + ("A" * 400), "metadata": {"x": 1}},
            {"memory_type": "experience", "occurred_at": "2026-12-17", "score": 0.91, "text": "Duplicate text " + ("A" * 400)},
            {"memory_type": "world", "occurred_at": "2026-12-17", "score": 0.85, "text": "Second unique memory"},
            {"memory_type": "world", "occurred_at": "2026-12-17", "score": 0.80, "text": "Third unique memory"},
            {"memory_type": "world", "occurred_at": "2026-12-17", "score": 0.70, "text": "Fourth should be trimmed"},
        ],
        max_items=3,
        max_chars=260,
    )
    assert len(mems) == 3
    assert len(mems[0]["text"]) == 260
    assert all("metadata" not in m for m in mems)

    slept: list[float] = []

    async def fake_sleep(secs: float):
        slept.append(secs)

    monkeypatch.setattr(wf_module.asyncio, "sleep", fake_sleep)

    class _FlakyRateLimitAgent:
        def __init__(self, fail_times: int, msg: str = "HTTP 429 rate_limit_exceeded: Used 7000, Requested 2000. Please try again in 2.5s."):
            self.calls = 0
            self.fail_times = fail_times
            self.msg = msg
            self.model = type("M", (), {"model_name": "openai/gpt-oss-20b"})()

        async def run(self, _prompt: str):
            self.calls += 1
            if self.calls <= self.fail_times:
                raise RuntimeError(self.msg)
            return _DummyResult("ok")

    res = await wf_module._run_agent_with_rate_limit_retry(_FlakyRateLimitAgent(fail_times=2), "hi", max_attempts=3)
    assert res.output == "ok"
    assert slept == [4.0, 4.0]

    slept.clear()
    wf_module.clear_quota_cooldowns()
    daily_agent = _FlakyRateLimitAgent(
        fail_times=5,
        msg="Error code: 429 - Rate limit reached for model `openai/gpt-oss-20b` on tokens per day (TPD): Limit 200000, Used 200000. Please try again in 4h32m10s.",
    )
    with pytest.raises(wf_module.GroqQuotaExhaustedError) as exc_info:
        await wf_module._run_agent_with_rate_limit_retry(daily_agent, "hi", max_attempts=2)
    assert daily_agent.calls == 1
    assert slept == []
    assert exc_info.value.is_daily_limit is True
    assert exc_info.value.retry_after_seconds == 16330

    # Cooldown prevents retry storms across subsequent agents on the same exhausted model
    second_agent = _FlakyRateLimitAgent(fail_times=0)
    with pytest.raises(wf_module.GroqQuotaExhaustedError, match="cooldown active"):
        await wf_module._run_agent_with_rate_limit_retry(second_agent, "hi", max_attempts=2)
    assert second_agent.calls == 0
    wf_module.clear_quota_cooldowns()


@pytest.mark.asyncio
async def test_all_agents_default_to_20b_with_token_caps_and_authorized_fallback(client, monkeypatch):
    from contextlib import contextmanager
    from app.agents.groq_agents import (
        build_analyst_agent,
        build_authorized_fallback_model,
        build_commander_agent,
        build_critic_agent,
        build_reporter_agent,
    )
    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if settings.groq_api_key and not settings.groq_api_key.startswith("gsk_your_"):
        expected_caps = {
            build_commander_agent: 700,
            build_analyst_agent: 1400,
            build_critic_agent: 850,
            build_reporter_agent: 1400,
        }
        for builder, cap in expected_caps.items():
            ag = builder()
            assert ag.model.model_name == "openai/gpt-oss-20b"
            assert ag.model_settings["max_tokens"] == cap

        # Default fallback is None, and 120b is never authorized as automatic fallback
        monkeypatch.setattr(settings, "groq_fallback_model", "")
        assert build_authorized_fallback_model("openai/gpt-oss-20b") is None
        monkeypatch.setattr(settings, "groq_fallback_model", "openai/gpt-oss-120b")
        assert build_authorized_fallback_model("openai/gpt-oss-20b") is None
        monkeypatch.setattr(settings, "groq_fallback_model", "qwen/qwen3.8-27b")
        fb = build_authorized_fallback_model("openai/gpt-oss-20b")
        assert fb is not None and fb.model_name == "qwen/qwen3.8-27b"

        class _OverrideAgent:
            def __init__(self):
                self.model = type("M", (), {"model_name": "openai/gpt-oss-20b"})()
                self._active = "openai/gpt-oss-20b"

            @contextmanager
            def override(self, model):
                prev = self._active
                self._active = model.model_name
                try:
                    yield
                finally:
                    self._active = prev

            async def run(self, _prompt: str):
                if self._active == "openai/gpt-oss-20b":
                    raise RuntimeError("HTTP 429 tokens per day (TPD) exhausted. Try again in 2h0m0s.")
                return _DummyResult(f"recovered:{self._active}")

        wf_module.clear_quota_cooldowns()
        fb_res = await wf_module._run_agent_with_rate_limit_retry(_OverrideAgent(), "hi")
        assert fb_res.output == "recovered:qwen/qwen3.8-27b"
        wf_module.clear_quota_cooldowns()

    async def fake_workflow(_incident, *, mode: str, use_band: bool = False):
        raise wf_module.GroqQuotaExhaustedError(
            "Groq daily token limit (TPD) exhausted.",
            retry_after_seconds=3600,
            is_daily_limit=True,
        )

    monkeypatch.setattr("app.services.investigation_service.run_five_agent_workflow", fake_workflow)

    inc_res = await client.post(
        "/api/v1/incidents",
        json={
            "title": "Quota Handling Verification",
            "service_name": "Payment Service",
            "severity": "high",
            "raw_logs": "ERROR timeout",
        },
    )
    inc_id = inc_res.json()["id"]

    inv_res = await client.post(
        f"/api/v1/investigations/incidents/{inc_id}/investigate?mode=without_memory"
    )
    assert inv_res.status_code == 429
    assert inv_res.headers.get("retry-after") == "3600"
    assert "TPD" in inv_res.json()["detail"]

    # Ensure failed investigation was NOT persisted as completed
    detail_res = await client.get(f"/api/v1/incidents/{inc_id}")
    assert detail_res.json()["investigations"][0]["status"] == "failed"


def test_band_worker_model_budget_and_concise_recall_tool(monkeypatch):
    from types import SimpleNamespace
    from app.agents import band_workers
    from app.core.config import get_settings

    settings = get_settings()
    if settings.groq_api_key and not settings.groq_api_key.startswith("gsk_your_"):
        llm = band_workers._build_groq_llm()
        assert llm.model_name == "openai/gpt-oss-20b"
        assert llm.settings["max_tokens"] == 1000

    seen_limits: list[int] = []

    async def fake_recall(_self, *, query: str, limit: int = 3):
        seen_limits.append(limit)
        return [SimpleNamespace(memory_type="experience", text="X" * 400)]

    monkeypatch.setattr(band_workers.HindsightService, "recall_incidents", fake_recall)
    out = band_workers._hindsight_recall_tool("pool exhausted")
    assert seen_limits == [3]
    assert len(out) <= len("[experience] ") + 260
