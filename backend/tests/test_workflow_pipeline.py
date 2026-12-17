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
    compact = wf_module._compact_logs("ERROR line1\n\n" + ("x" * 2000) + "\nERROR final_line", max_chars=200)
    assert len(compact) <= 200
    assert "ERROR line1" in compact and "ERROR final_line" in compact

    mems = wf_module._compact_memories(
        [{"memory_type": "experience", "occurred_at": "2026-12-17", "score": 0.91234, "text": "A" * 500, "metadata": {"x": 1}}] * 6,
        max_items=4,
        max_chars=300,
    )
    assert len(mems) == 4
    assert all(len(m["text"]) == 300 and "metadata" not in m for m in mems)

    slept: list[float] = []

    async def fake_sleep(secs: float):
        slept.append(secs)

    monkeypatch.setattr(wf_module.asyncio, "sleep", fake_sleep)

    class _FlakyRateLimitAgent:
        def __init__(self, fail_times: int, msg: str = "HTTP 429 rate_limit_exceeded: Used 7000, Requested 2000. Please try again in 2.5s."):
            self.calls = 0
            self.fail_times = fail_times
            self.msg = msg

        async def run(self, _prompt: str):
            self.calls += 1
            if self.calls <= self.fail_times:
                raise RuntimeError(self.msg)
            return _DummyResult("ok")

    res = await wf_module._run_agent_with_rate_limit_retry(_FlakyRateLimitAgent(fail_times=2), "hi", max_attempts=3)
    assert res.output == "ok"
    assert slept == [4.0, 4.0]

    slept.clear()
    daily_agent = _FlakyRateLimitAgent(
        fail_times=5,
        msg="Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): Limit 200000, Used 200000. Please try again in 4h32m10s.",
    )
    with pytest.raises(wf_module.GroqQuotaExhaustedError) as exc_info:
        await wf_module._run_agent_with_rate_limit_retry(daily_agent, "hi", max_attempts=3)
    assert daily_agent.calls == 1
    assert slept == []
    assert exc_info.value.is_daily_limit is True
    assert exc_info.value.retry_after_seconds == 16330


@pytest.mark.asyncio
async def test_all_agents_default_to_20b_and_api_returns_429_with_retry_after(client, monkeypatch):
    from app.agents.groq_agents import (
        build_analyst_agent,
        build_commander_agent,
        build_critic_agent,
        build_reporter_agent,
    )
    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if settings.groq_api_key and not settings.groq_api_key.startswith("gsk_your_"):
        for builder in (build_commander_agent, build_analyst_agent, build_critic_agent, build_reporter_agent):
            ag = builder()
            assert ag.model.model_name == "openai/gpt-oss-20b"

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
