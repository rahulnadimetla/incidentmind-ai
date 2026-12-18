from types import SimpleNamespace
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
from app.models.models import Incident, Investigation
from app.services.hindsight_service import HindsightService, clear_hindsight_caches


class _DummyRes:
    def __init__(self, output):
        self.output = output


class _DummyAgent:
    def __init__(self, outputs):
        self._outputs = list(outputs)

    async def run(self, _prompt: str):
        return _DummyRes(self._outputs.pop(0))


@pytest.mark.asyncio
async def test_bug1_incident_status_remains_synchronized_after_failed_followup(test_app, client, monkeypatch):
    _, session_maker = test_app

    async with session_maker() as db:
        inc = Incident(
            incident_code="INC-2026-003",
            title="Pool Exhaustion Sync Test",
            service_name="Payment Service",
            category="database",
            severity="critical",
            status="open",
            raw_logs="ERROR HikariPool-1 exhausted",
            error_signature="HikariPool-1 exhausted",
        )
        db.add(inc)
        await db.flush()
        db.add(
            Investigation(
                incident_id=inc.id,
                mode="with_memory",
                status="completed",
                root_cause_summary="Pool saturated",
                confidence_score=0.72,
            )
        )
        await db.commit()
        inc_id = inc.id

    async def fail_wf(_incident, *, mode: str, use_band: bool = False):
        raise RuntimeError("Simulated transient failure")

    monkeypatch.setattr("app.services.investigation_service.run_five_agent_workflow", fail_wf)

    res = await client.post(f"/api/v1/investigations/incidents/{inc_id}/investigate?mode=with_memory")
    assert res.status_code == 400

    inc_list = await client.get("/api/v1/incidents")
    overview = await client.get("/api/v1/analytics/overview")
    detail = await client.get(f"/api/v1/incidents/{inc_id}")
    statuses = {
        inc_list.json()[0]["status"],
        overview.json()["recent_incidents"][0]["status"],
        detail.json()["status"],
    }
    assert statuses == {"awaiting_approval"}


@pytest.mark.asyncio
async def test_bug2_and_bug4_exclude_current_incident_and_ground_memory_summary(monkeypatch):
    clear_hindsight_caches()

    class _FakeRecallClient:
        def recall(self, **_kwargs):
            return SimpleNamespace(
                results=[
                    {
                        "id": "self-mem",
                        "type": "experience",
                        "text": "Verified Incident [INC-2026-005] Current incident leaked record.",
                        "score": 0.99,
                        "metadata": {"incident_id": "inc-curr-5", "incident_code": "INC-2026-005"},
                    },
                    {
                        "id": "hist-1",
                        "type": "experience",
                        "text": "Incident INC-2026-001 fixed by adding idx_settlement_status.",
                        "score": 0.91,
                        "metadata": {"incident_id": "inc-hist-1", "incident_code": "INC-2026-001"},
                    },
                ]
            )

        def close(self):
            pass

    svc = HindsightService()
    monkeypatch.setattr(svc, "_create_client", lambda: _FakeRecallClient())

    recalled = await svc.recall_incidents(
        query="settlement_batches timeout",
        limit=3,
        exclude_incident_id="inc-curr-5",
        exclude_incident_code="INC-2026-005",
    )
    assert len(recalled) == 1
    assert recalled[0].metadata["incident_code"] == "INC-2026-001"

    # Also test end-to-end Bug 4 inside workflow when Reflect returns "don't have any information"
    async def fake_reflect_denial(_self, **_kwargs):
        return "I'm sorry, but I don't have any information on that incident."

    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect_denial)
    monkeypatch.setattr(
        HindsightService,
        "recall_incidents",
        lambda self, **kw: _async_return(recalled),
    )

    triage = CommanderTriage(
        incident_summary="Timeout on payments",
        suspected_domain="database",
        key_log_signals=["timeout 30002ms"],
        memory_search_query="settlement_batches timeout",
        handoff_message_to_memory_agent="@memory-retriever Recall similar timeouts.",
    )
    draft = RootCauseDraft(
        primary_root_cause="Unindexed settlement_batches query",
        evidence=[
            EvidenceClaim(
                source="hindsight_memory",
                claim="INC-2026-001 resolved by idx_settlement_status",
                fact_status="historical_verified",
                citation="hindsight:INC-2026-001",
            )
        ],
        confidence_score=0.85,
        confidence_explanation="Supported by INC-2026-001",
        uncertainty_notes="Check index on live DB",
        recommended_steps=[
            TroubleshootingAction(
                step_number=1,
                action="Run EXPLAIN ANALYZE",
                rationale="Verify scan",
                requires_human_approval=True,
                risk_level="low",
            )
        ],
        used_historical_memory=True,
        handoff_message_to_critic="@critic-verifier Check evidence.",
    )
    critic = CriticVerification(
        approved_for_reporting=True,
        challenges_raised=[],
        unsupported_claims_flagged=[],
        adjusted_confidence_score=0.85,
        verification_notes="Supported by INC-2026-001.",
        handoff_message="@resolution-reporter Report ready.",
    )
    report = FinalResolutionReport(
        executive_summary="Matched INC-2026-001",
        verified_facts=["INC-2026-001 fixed by idx_settlement_status"],
        hypotheses=[],
        historical_lessons_applied=["idx_settlement_status"],
        recommended_steps=[],
        human_approval_required_notice="Engineer approval required.",
        report_markdown="# Report",
    )
    monkeypatch.setattr(wf_module, "build_commander_agent", lambda: _DummyAgent([triage]))
    monkeypatch.setattr(wf_module, "build_analyst_agent", lambda: _DummyAgent([draft]))
    monkeypatch.setattr(wf_module, "build_critic_agent", lambda: _DummyAgent([critic]))
    monkeypatch.setattr(wf_module, "build_reporter_agent", lambda: _DummyAgent([report]))

    inc = Incident(
        id="inc-curr-5",
        incident_code="INC-2026-005",
        title="Database Connection Timeout",
        service_name="Payment Service",
        environment="production",
        category="database",
        severity="critical",
        raw_logs="ERROR timeout 30002ms",
        error_signature="ERROR timeout 30002ms",
    )
    wf_res = await wf_module.run_five_agent_workflow(inc, mode="with_memory", use_band=False)
    assert "don't have any information" not in wf_res.hindsight_reflection.lower()
    assert "INC-2026-001" in wf_res.hindsight_reflection
    clear_hindsight_caches()


async def _async_return(val):
    return val


def test_bug3_critic_never_approves_unsupported_claims_and_hygiene_downgrades_fake_history():
    draft = RootCauseDraft(
        primary_root_cause="Speculative cause",
        evidence=[
            EvidenceClaim(
                source="hindsight_memory",
                claim="Fabricated past fix",
                fact_status="historical_verified",
                citation="fake:1",
            )
        ],
        confidence_score=0.9,
        confidence_explanation="Claimed history",
        uncertainty_notes="None",
        recommended_steps=[],
        used_historical_memory=True,
    )
    sanitized = wf_module._enforce_evidence_hygiene(draft, recalled_count=0)
    assert sanitized.used_historical_memory is False
    assert sanitized.evidence[0].fact_status == "hypothesis"
    assert sanitized.evidence[0].source == "system_inference"

    contradictory_verdict = CriticVerification(
        approved_for_reporting=True,
        challenges_raised=["Unverified root cause"],
        unsupported_claims_flagged=["Fabricated past fix"],
        adjusted_confidence_score=0.88,
        verification_notes="Flagged unsupported claim.",
        handoff_message="Proceed",
    )
    fixed = wf_module._enforce_critic_consistency(sanitized, contradictory_verdict)
    assert fixed.approved_for_reporting is False
    assert fixed.adjusted_confidence_score <= 0.65


@pytest.mark.asyncio
async def test_bug5_missing_mode_a_is_null_not_zero(test_app, client):
    _, session_maker = test_app
    async with session_maker() as db:
        inc = Incident(
            incident_code="INC-2026-004",
            title="Only Mode B Ran",
            service_name="Payment Service",
            category="database",
            severity="high",
            status="awaiting_approval",
            raw_logs="ERROR pool",
            error_signature="ERROR pool",
        )
        db.add(inc)
        await db.flush()
        db.add(
            Investigation(
                incident_id=inc.id,
                mode="with_memory",
                status="completed",
                root_cause_summary="Pool lock",
                confidence_score=0.64,
            )
        )
        await db.commit()

    overview = await client.get("/api/v1/analytics/overview")
    assert overview.status_code == 200
    comp = overview.json()["confidence_comparison"]
    assert comp == [{"incident": "INC-2026-004", "without_memory": None, "with_memory": 64.0}]


@pytest.mark.asyncio
async def test_bug6_failed_investigation_and_blank_resolution_cannot_be_retained(test_app, client, monkeypatch):
    _, session_maker = test_app
    retain_called = False

    async def fake_retain(self, **_kwargs):
        nonlocal retain_called
        retain_called = True
        return {"retained": True}

    monkeypatch.setattr(HindsightService, "retain_verified_resolution", fake_retain)

    async with session_maker() as db:
        inc = Incident(
            incident_code="INC-2026-099",
            title="Failed Run",
            service_name="Payment Service",
            category="database",
            severity="high",
            status="open",
            raw_logs="ERROR",
            error_signature="ERROR",
        )
        db.add(inc)
        await db.flush()
        failed_inv = Investigation(
            incident_id=inc.id,
            mode="with_memory",
            status="failed",
            error_message="429 quota exhausted",
        )
        db.add(failed_inv)
        await db.commit()
        failed_inv_id = failed_inv.id

    res = await client.post(
        f"/api/v1/investigations/{failed_inv_id}/feedback",
        json={
            "engineer_name": "Priya",
            "decision": "approved",
            "actual_root_cause": "Trying to retain failed investigation",
            "actual_resolution_steps": "Should be rejected by gate",
            "outcome_notes": "",
        },
    )
    assert res.status_code == 400
    assert retain_called is False

    monkeypatch.undo()
    svc = HindsightService()
    with pytest.raises(ValueError):
        await svc.retain_verified_resolution(
            incident_id="id",
            incident_code="INC-1",
            title="Title",
            service_name="Service",
            category="database",
            severity="high",
            error_signature="err",
            actual_root_cause="   ",
            actual_resolution_steps="valid steps here",
            outcome_notes="",
            engineer_name="Priya",
        )


@pytest.mark.asyncio
async def test_critic_never_claims_all_supported_when_hypothesis_and_uncertainty_exist(monkeypatch):
    clear_hindsight_caches()

    async def fake_recall(_self, **_kwargs):
        from app.schemas.schemas import RecalledMemoryItem

        return [
            RecalledMemoryItem(
                memory_id="hist-1",
                memory_type="experience",
                text="INC-2026-001 resolved by indexing settlement_batches.",
                score=0.91,
                metadata={"incident_id": "inc-1", "incident_code": "INC-2026-001"},
            )
        ]

    async def fake_reflect(_self, **_kwargs):
        return "Historical INC-2026-001 involved an unindexed query on settlement_batches."

    monkeypatch.setattr(HindsightService, "recall_incidents", fake_recall)
    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect)

    triage = CommanderTriage(
        incident_summary="Payment DB pool timeout",
        suspected_domain="database",
        key_log_signals=["HikariPool-1 - Connection is not available, request timed out after 30002ms"],
        memory_search_query="HikariPool-1 timeout Payment Service",
        handoff_message_to_memory_agent="@memory-retriever Recall similar timeouts.",
    )
    initial_draft = RootCauseDraft(
        primary_root_cause="Database connection pool exhausted due to unindexed SQL query.",
        alternative_hypotheses=["Connection leak under burst traffic", "External gateway latency spike"],
        evidence=[
            EvidenceClaim(
                source="current_logs",
                claim="HikariPool-1 - Connection is not available, request timed out after 30002ms",
                fact_status="observed_fact",
                citation="log:1",
            ),
            EvidenceClaim(
                source="hindsight_memory",
                claim="INC-2026-001 resolved by indexing settlement_batches.",
                fact_status="historical_verified",
                citation="hindsight:INC-2026-001",
            ),
            EvidenceClaim(
                source="system_inference",
                claim="Unindexed SQL query causing connection pool exhaustion",
                fact_status="hypothesis",
                citation="inferred_from_INC-2026-001",
            ),
        ],
        confidence_score=0.82,
        confidence_explanation="Timed out in logs; historical pattern matches pool exhaustion.",
        uncertainty_notes="Current SQL query is not logged and may differ from the historical settlement_batches query.",
        recommended_steps=[
            TroubleshootingAction(
                step_number=1,
                action="Inspect pg_stat_activity for active slow queries",
                rationale="Verify whether an unindexed query is actually running",
                requires_human_approval=True,
                risk_level="low",
            )
        ],
        used_historical_memory=True,
        handoff_message_to_critic="@critic-verifier Verify root cause against logs and Hindsight.",
    )
    revised_draft = initial_draft.model_copy(deep=True)
    contradictory_critic = CriticVerification(
        approved_for_reporting=True,
        challenges_raised=[],
        unsupported_claims_flagged=[],
        adjusted_confidence_score=0.88,
        verification_notes="All primary claims are supported by observed logs.",
        handoff_message="All primary claims are supported by observed logs; proceed to report.",
    )
    leaky_report = FinalResolutionReport(
        executive_summary="Confirmed root cause: unindexed SQL query exhausted connection pool.",
        verified_facts=[
            "HikariPool-1 - Connection is not available, request timed out after 30002ms",
            "Unindexed SQL query causing connection pool exhaustion",
        ],
        hypotheses=[],
        historical_lessons_applied=["INC-2026-001 resolved by indexing settlement_batches."],
        recommended_steps=initial_draft.recommended_steps,
        human_approval_required_notice="Engineer approval required before applying remediation.",
        report_markdown="# Incident Report\n## Root Cause\nConnection pool exhaustion.",
    )

    monkeypatch.setattr(wf_module, "build_commander_agent", lambda: _DummyAgent([triage]))
    monkeypatch.setattr(wf_module, "build_analyst_agent", lambda: _DummyAgent([initial_draft, revised_draft]))
    monkeypatch.setattr(wf_module, "build_critic_agent", lambda: _DummyAgent([contradictory_critic]))
    monkeypatch.setattr(wf_module, "build_reporter_agent", lambda: _DummyAgent([leaky_report]))

    inc = Incident(
        id="inc-006",
        incident_code="INC-2026-006",
        title="Payment Database Timeout",
        service_name="Payment Service",
        environment="production",
        category="database",
        severity="critical",
        raw_logs="ERROR HikariPool-1 - Connection is not available, request timed out after 30002ms",
        error_signature="HikariPool-1 timeout",
    )

    wf_res = await wf_module.run_five_agent_workflow(inc, mode="with_memory", use_band=False)

    # Req 1, 2, 3, 5: Critic must never approve or claim all primary claims are supported by logs when hypothesis exists
    assert "probable" in wf_res.root_cause_summary.lower()
    assert "not confirmed" in wf_res.root_cause_summary.lower()
    notes_low = wf_res.critic_verdict_json["verification_notes"].lower()
    assert "all primary claims are supported" not in notes_low
    assert wf_res.critic_verdict_json["approved_for_reporting"] is False
    assert wf_res.confidence_score <= 0.65
    flagged_joined = " ".join(wf_res.critic_verdict_json["unsupported_claims_flagged"]).lower()
    assert "unindexed sql query" in flagged_joined

    # Req 2, 4: Final report keeps hypotheses out of verified_facts and preserves uncertainty & alternatives
    reporter_ev = [e for e in wf_res.events if e.agent_role == "resolution_reporter"][-1]
    verified_joined = " ".join(reporter_ev.payload_json["verified_facts"]).lower()
    hypotheses_joined = " ".join(reporter_ev.payload_json["hypotheses"]).lower()
    assert "unindexed sql query" not in verified_joined
    assert "unindexed sql query" in hypotheses_joined
    assert "connection leak under burst traffic" in hypotheses_joined

    md_low = wf_res.final_report_markdown.lower()
    assert "not confirmed" in md_low
    assert "may differ from the historical settlement_batches query" in md_low
    assert "connection leak under burst traffic" in md_low
    clear_hindsight_caches()


@pytest.mark.asyncio
async def test_learning_gate_placeholder_rejection_and_no_default_approval(test_app, client):
    from pathlib import Path

    _, session_maker = test_app
    async with session_maker() as db:
        inc = Incident(
            incident_code="INC-2026-106",
            title="Verification Gate Test",
            service_name="Payment Service",
            category="database",
            severity="high",
            status="awaiting_approval",
            raw_logs="ERROR timeout",
            error_signature="ERROR timeout",
        )
        db.add(inc)
        await db.flush()
        inv = Investigation(
            incident_id=inc.id,
            mode="with_memory",
            status="completed",
            root_cause_summary="Probable (not confirmed): query lock",
            confidence_score=0.62,
        )
        db.add(inv)
        await db.commit()
        inv_id = inv.id

    res = await client.post(
        f"/api/v1/investigations/{inv_id}/feedback",
        json={
            "engineer_name": "Priya",
            "decision": "approved",
            "actual_root_cause": "unknown",
            "actual_resolution_steps": "Applied index after verifying pg_stat_activity",
            "outcome_notes": "",
        },
    )
    assert res.status_code == 400

    workspace_tsx = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "pages"
        / "InvestigationWorkspacePage.tsx"
    ).read_text(encoding="utf-8")
    assert "useState<FeedbackDecision>('approved')" not in workspace_tsx
    assert "useState<FeedbackDecision | ''>('')" in workspace_tsx
    assert "Probable / Unconfirmed" in workspace_tsx
    assert "Unsupported Hypotheses" in workspace_tsx
    assert "formatCriticVerdict" in workspace_tsx


def test_critic_verdict_is_concise_and_avoids_duplicated_evidence_or_uncertainty():
    draft = RootCauseDraft(
        primary_root_cause="Probable (not confirmed): DB pool exhausted due to unindexed SQL query.",
        alternative_hypotheses=["Connection leak"],
        evidence=[
            EvidenceClaim(
                source="current_logs",
                claim="HikariPool-1 - Connection is not available, request timed out after 30002ms",
                fact_status="observed_fact",
                citation="log:1",
            ),
            EvidenceClaim(
                source="system_inference",
                claim="Unindexed SQL query causing connection pool exhaustion",
                fact_status="hypothesis",
                citation="inferred",
            ),
        ],
        confidence_score=0.62,
        confidence_explanation="Timeout observed.",
        uncertainty_notes="Current SQL query may differ from historical settlement_batches query.",
        recommended_steps=[],
        used_historical_memory=True,
    )
    repetitive_verdict = CriticVerification(
        approved_for_reporting=True,
        challenges_raised=[],
        unsupported_claims_flagged=[],
        adjusted_confidence_score=0.84,
        verification_notes=(
            "Observed logs establish: HikariPool-1 - Connection is not available, request timed out after 30002ms. "
            "Unindexed SQL query causing connection pool exhaustion. "
            "Evidence is incomplete: the root cause is probable but not confirmed. "
            "Current SQL query may differ from historical settlement_batches query."
        ),
        handoff_message="All primary claims are supported by observed logs.",
    )
    fixed = wf_module._enforce_critic_consistency(draft, repetitive_verdict)
    notes_low = fixed.verification_notes.lower()
    assert fixed.approved_for_reporting is False
    assert fixed.adjusted_confidence_score == 0.65
    assert "hikaripool-1 - connection is not available" not in notes_low
    assert "evidence is incomplete" not in notes_low
    assert "may differ from" not in notes_low
    assert len(fixed.verification_notes) <= 140
    assert fixed.unsupported_claims_flagged == ["Unindexed SQL query causing connection pool exhaustion"]


@pytest.mark.asyncio
async def test_structured_output_token_truncation_and_invalid_json_fail_safely(client):
    from contextlib import contextmanager
    import json
    from pydantic_ai.exceptions import UnexpectedModelBehavior

    # 1. Token truncation recovers once on concise retry with bumped completion cap
    class _TruncatingAgent:
        def __init__(self, fail_times: int):
            self.calls = 0
            self.fail_times = fail_times
            self.model = type("M", (), {"model_name": "openai/gpt-oss-20b"})()
            self.model_settings = {"max_tokens": 450}
            self.override_caps: list[int] = []
            self.prompts: list[str] = []

        @contextmanager
        def override(self, model_settings=None, **_kwargs):
            prev = self.model_settings
            if isinstance(model_settings, dict):
                self.model_settings = model_settings
                if isinstance(model_settings.get("max_tokens"), int):
                    self.override_caps.append(model_settings["max_tokens"])
            try:
                yield
            finally:
                self.model_settings = prev

        async def run(self, prompt: str):
            self.calls += 1
            self.prompts.append(prompt)
            if self.calls <= self.fail_times:
                raise RuntimeError(
                    "Error code: 400 - {'error': {'code': 'json_validate_failed', "
                    "'message': 'max completion tokens reached before generating a valid document.'}}"
                )
            return _DummyRes({"ok": True})

    recoverable = _TruncatingAgent(fail_times=1)
    res = await wf_module._run_agent_with_rate_limit_retry(recoverable, "Verify draft", max_attempts=2)
    assert res.output == {"ok": True}
    assert recoverable.calls == 2
    assert recoverable.override_caps == [800]
    assert "COMPLETE valid JSON object" in recoverable.prompts[1]

    # 2. Persistent token truncation raises StructuredOutputValidationError (never silently succeeds)
    always_truncated = _TruncatingAgent(fail_times=5)
    with pytest.raises(wf_module.StructuredOutputValidationError) as exc_info:
        await wf_module._run_agent_with_rate_limit_retry(always_truncated, "Verify draft", max_attempts=2)
    assert exc_info.value.is_token_truncation is True
    assert "json_validate_failed" in str(exc_info.value)

    # 3. Persistent invalid JSON via API marks investigation failed and returns HTTP 502
    class _InvalidJsonAgent:
        def __init__(self):
            self.model = type("M", (), {"model_name": "openai/gpt-oss-20b"})()
            self.model_settings = {"max_tokens": 850}

        async def run(self, _prompt: str):
            raise UnexpectedModelBehavior("Exceeded maximum retries (2) for output validation")

    inc_res = await client.post(
        "/api/v1/incidents",
        json={
            "title": "Reporter JSON Validation Failure Test",
            "service_name": "Payment Service",
            "severity": "high",
            "raw_logs": "ERROR HikariPool-1 timeout",
        },
    )
    inc_id = inc_res.json()["id"]

    with pytest.MonkeyPatch.context() as mp:
        triage = CommanderTriage(
            incident_summary="Timeout",
            suspected_domain="database",
            key_log_signals=["timeout"],
            memory_search_query="timeout",
            handoff_message_to_memory_agent="@memory-retriever Search",
        )
        draft = RootCauseDraft(
            primary_root_cause="Probable timeout",
            evidence=[EvidenceClaim(source="current_logs", claim="ERROR HikariPool-1 timeout", fact_status="observed_fact")],
            confidence_score=0.6,
            confidence_explanation="Log",
            uncertainty_notes="Needs check",
            recommended_steps=[],
        )
        mp.setattr(wf_module, "build_commander_agent", lambda: _DummyAgent([triage]))
        mp.setattr(wf_module, "build_analyst_agent", lambda: _DummyAgent([draft]))
        mp.setattr(wf_module, "build_critic_agent", lambda: _InvalidJsonAgent())

        inv_res = await client.post(f"/api/v1/investigations/incidents/{inc_id}/investigate?mode=without_memory")
        assert inv_res.status_code == 502
        assert "invalid or incomplete JSON" in inv_res.json()["detail"]

    detail_res = await client.get(f"/api/v1/incidents/{inc_id}")
    assert detail_res.json()["status"] == "open"
    assert detail_res.json()["investigations"][0]["status"] == "failed"

    # 4. Oversized duplicate evidence is deduplicated/compacted while keeping all fact_status types
    bloated_draft = RootCauseDraft(
        primary_root_cause="Pool exhaustion caused by unindexed query",
        alternative_hypotheses=["Leak", "Leak", "Network blip", "Extra dropped"],
        evidence=[
            EvidenceClaim(source="current_logs", claim="HikariPool-1 timeout " + ("A" * 260), fact_status="observed_fact", citation="log:1"),
            EvidenceClaim(source="current_logs", claim="HikariPool-1 timeout " + ("A" * 260), fact_status="observed_fact", citation="log:1"),
            EvidenceClaim(source="current_logs", claim="Active connections 50/50", fact_status="observed_fact", citation="log:2"),
            EvidenceClaim(source="current_logs", claim="Thread pool queue full", fact_status="observed_fact", citation="log:3"),
            EvidenceClaim(source="current_logs", claim="Retry queue exhausted", fact_status="observed_fact", citation="log:4"),
            EvidenceClaim(source="current_logs", claim="Extra observed 5", fact_status="observed_fact", citation="log:5"),
            EvidenceClaim(source="hindsight_memory", claim="INC-2026-001 resolved via idx_settlement_status", fact_status="historical_verified", citation="hindsight:1"),
            EvidenceClaim(source="system_inference", claim="Unindexed SQL query causing lock", fact_status="hypothesis", citation="inferred"),
        ],
        confidence_score=0.7,
        confidence_explanation="Test",
        uncertainty_notes="Needs check",
        recommended_steps=[
            TroubleshootingAction(step_number=i, action=f"Step {i}", rationale="Test", requires_human_approval=True, risk_level="low")
            for i in range(1, 6)
        ],
        used_historical_memory=True,
    )
    hygienic = wf_module._enforce_evidence_hygiene(bloated_draft, recalled_count=1)
    assert len(hygienic.evidence) == 5
    assert {e.fact_status for e in hygienic.evidence} == {"observed_fact", "historical_verified", "hypothesis"}
    compact_json = json.loads(wf_module._compact_draft_for_downstream(hygienic, include_steps=True))
    assert len(compact_json["evidence"]) == len(hygienic.evidence) == 5
    assert {e["fact_status"] for e in compact_json["evidence"]} == {"observed_fact", "historical_verified", "hypothesis"}
    assert len(compact_json["recommended_steps"]) <= 3


@pytest.mark.asyncio
async def test_numeric_log_facts_preserved_across_agents_and_validated_against_raw_logs(monkeypatch):
    clear_hindsight_caches()

    raw_logs = "\n".join(
        [
            "ERROR HikariPool-1 - Connection is not available, request timed out after 30002ms",
            *[f"2026-12-18 INFO heartbeat line {i}" for i in range(40)],
            "Waiting threads: 142",
            "Active connections: 50/50",
        ]
    )
    compact = wf_module._compact_logs(raw_logs, max_chars=450)
    assert "Waiting threads: 142" in compact
    assert "Active connections: 50/50" in compact
    assert "heartbeat line" not in compact

    class _CaptureAgent:
        def __init__(self, output):
            self.output = output
            self.prompts: list[str] = []

        async def run(self, prompt: str):
            self.prompts.append(prompt)
            return _DummyRes(self.output)

    async def fake_recall(_self, **_kwargs):
        from app.schemas.schemas import RecalledMemoryItem

        return [
            RecalledMemoryItem(
                memory_id="hist-1",
                memory_type="experience",
                text="INC-2026-001 fixed by indexing settlement_batches.",
                score=0.9,
                metadata={"incident_id": "inc-1", "incident_code": "INC-2026-001"},
            )
        ]

    async def fake_reflect(_self, **_kwargs):
        return "INC-2026-001 resolved by indexing settlement_batches."

    monkeypatch.setattr(HindsightService, "recall_incidents", fake_recall)
    monkeypatch.setattr(HindsightService, "reflect_on_incidents", fake_reflect)

    triage = CommanderTriage(
        incident_summary="DB timeout with 142 waiting threads",
        suspected_domain="database",
        key_log_signals=["HikariPool-1 timeout 30002ms", "Waiting threads: 142"],
        memory_search_query="HikariPool timeout Payment Service",
        handoff_message_to_memory_agent="@memory-retriever Search history.",
    )
    draft = RootCauseDraft(
        primary_root_cause="DB pool exhaustion due to unindexed SQL query.",
        alternative_hypotheses=["Connection leak"],
        evidence=[
            EvidenceClaim(
                source="current_logs",
                claim="Waiting threads: 142",
                fact_status="observed_fact",
                citation="log:waiting_threads",
            ),
            EvidenceClaim(
                source="current_logs",
                claim="999 waiting threads invented hallucination",
                fact_status="observed_fact",
                citation="log:hallucinated",
            ),
            EvidenceClaim(
                source="hindsight_memory",
                claim="INC-2026-001 fixed by indexing settlement_batches.",
                fact_status="historical_verified",
                citation="hindsight:INC-2026-001",
            ),
            EvidenceClaim(
                source="system_inference",
                claim="Unindexed SQL query causing lock",
                fact_status="hypothesis",
                citation="inferred",
            ),
        ],
        confidence_score=0.72,
        confidence_explanation="Waiting threads 142 observed in logs.",
        uncertainty_notes="Current query may differ from historical query.",
        recommended_steps=[],
        used_historical_memory=True,
    )
    critic = CriticVerification(
        approved_for_reporting=False,
        challenges_raised=["142 waiting threads is unsupported by observed logs."],
        unsupported_claims_flagged=["142 waiting threads", "Unindexed SQL query causing lock"],
        adjusted_confidence_score=0.62,
        verification_notes="Claim 142 waiting threads is unsupported. Hypothesis remains unverified.",
        handoff_message="Probable (not confirmed); verify unindexed query hypothesis.",
    )
    report = FinalResolutionReport(
        executive_summary="Probable pool exhaustion.",
        verified_facts=["Waiting threads: 142"],
        hypotheses=["Unindexed SQL query causing lock"],
        historical_lessons_applied=["INC-2026-001"],
        recommended_steps=[],
        human_approval_required_notice="Engineer approval required.",
        report_markdown="# Report",
    )

    analyst_cap = _CaptureAgent(draft)
    critic_cap = _CaptureAgent(critic)
    reporter_cap = _CaptureAgent(report)
    monkeypatch.setattr(wf_module, "build_commander_agent", lambda: _CaptureAgent(triage))
    monkeypatch.setattr(wf_module, "build_analyst_agent", lambda: analyst_cap)
    monkeypatch.setattr(wf_module, "build_critic_agent", lambda: critic_cap)
    monkeypatch.setattr(wf_module, "build_reporter_agent", lambda: reporter_cap)

    inc = Incident(
        id="inc-142",
        incident_code="INC-2026-007",
        title="Payment Timeout",
        service_name="Payment Service",
        environment="production",
        category="database",
        severity="critical",
        raw_logs=raw_logs,
        error_signature="HikariPool-1 timeout",
    )
    wf_res = await wf_module.run_five_agent_workflow(inc, mode="with_memory", use_band=False)

    # 1 & 2 & 3: Critic receives Waiting threads: 142 in logs and exact same canonical evidence object
    assert "Waiting threads: 142" in analyst_cap.prompts[0]
    assert "Waiting threads: 142" in critic_cap.prompts[0]
    assert "Waiting threads: 142" in reporter_cap.prompts[0]

    # 4: Verified numeric log fact ("142 waiting threads") is cleared from false Critic flags,
    # while hallucinated numeric claim ("999 waiting threads") was downgraded to hypothesis & flagged
    by_claim = {e["claim"]: e for e in wf_res.evidence_json}
    assert by_claim["Waiting threads: 142"]["fact_status"] == "observed_fact"
    assert by_claim["999 waiting threads invented hallucination"]["fact_status"] == "hypothesis"

    flagged_low = [c.lower() for c in wf_res.critic_verdict_json["unsupported_claims_flagged"]]
    assert "142 waiting threads" not in flagged_low
    assert any("unindexed sql query" in c for c in flagged_low)
    assert any("999 waiting threads" in c for c in flagged_low)
    assert wf_res.critic_verdict_json["approved_for_reporting"] is False
    clear_hindsight_caches()
