import pytest

from app.agents.workflow import AgentStepRecord, WorkflowResult
from app.services import investigation_service


@pytest.mark.asyncio
async def test_memory_comparison_runs_both_modes_on_identical_incident(client, monkeypatch):
    async def fake_workflow(incident, *, mode: str, use_band: bool = False):
        if mode == "without_memory":
            return WorkflowResult(
                collaboration_backend="pydantic_ai_groq",
                band_room_id=None,
                root_cause_summary="Possible DB saturation without historical context.",
                confidence_score=0.58,
                confidence_explanation="No historical evidence available.",
                uncertainty_notes="Unclear whether query lock or network blip caused timeout.",
                evidence_json=[
                    {
                        "source": "current_logs",
                        "claim": "Connection timeout observed.",
                        "fact_status": "observed_fact",
                        "citation": "log:1",
                    }
                ],
                recommended_steps_json=[
                    {
                        "step_number": 1,
                        "action": "Inspect DB connection metrics",
                        "rationale": "Baseline triage",
                        "requires_human_approval": False,
                        "risk_level": "low",
                    }
                ],
                recalled_memories_json=[],
                hindsight_reflection="",
                critic_verdict_json={"approved_for_reporting": True},
                final_report_markdown="# Mode A Report",
                events=[
                    AgentStepRecord(
                        step_order=1,
                        agent_role="incident_commander",
                        agent_display_name="Agent 1: Incident Commander",
                        target_agent="root-cause-analyst",
                        event_type="handoff",
                        transport="pydantic_ai_groq",
                        summary="Baseline triage",
                    )
                ],
            )
        return WorkflowResult(
            collaboration_backend="pydantic_ai_groq",
            band_room_id=None,
            root_cause_summary="Recurring settlement_batches lock exhausting HikariPool.",
            confidence_score=0.89,
            confidence_explanation="Corroborated by recalled INC-2026-001 in Hindsight.",
            uncertainty_notes="Verify whether batch job schedule changed.",
            evidence_json=[
                {
                    "source": "hindsight_memory",
                    "claim": "INC-2026-001 resolved by indexing settlement_batches.",
                    "fact_status": "historical_verified",
                    "citation": "hindsight:INC-2026-001",
                }
            ],
            recommended_steps_json=[
                {
                    "step_number": 1,
                    "action": "Verify idx_settlement_status execution plan",
                    "rationale": "Matched previous verified resolution",
                    "requires_human_approval": True,
                    "risk_level": "medium",
                }
            ],
            recalled_memories_json=[{"memory_id": "m1", "memory_type": "experience", "text": "INC-2026-001"}],
            hindsight_reflection="Recurring pattern in Payment Service settlement locks.",
            critic_verdict_json={"approved_for_reporting": True},
            final_report_markdown="# Mode B Report",
            events=[
                AgentStepRecord(
                    step_order=1,
                    agent_role="memory_retriever",
                    agent_display_name="Agent 2: Memory Retrieval Agent",
                    target_agent="root-cause-analyst",
                    event_type="memory_recall",
                    transport="hindsight_client",
                    summary="Retrieved INC-2026-001",
                )
            ],
        )

    monkeypatch.setattr(investigation_service, "run_five_agent_workflow", fake_workflow)

    inc_res = await client.post(
        "/api/v1/incidents",
        json={
            "title": "Database Connection Timeout",
            "service_name": "Payment Service",
            "severity": "critical",
            "category": "database",
            "raw_logs": "ERROR Database connection timeout during payment processing",
        },
    )
    inc_id = inc_res.json()["id"]

    comp_res = await client.post(f"/api/v1/investigations/incidents/{inc_id}/compare")
    assert comp_res.status_code == 200
    data = comp_res.json()
    assert data["historical_matches_count"] == 1
    assert round(data["confidence_delta"], 2) == 0.31
    assert data["without_memory"]["mode"] == "without_memory"
    assert data["with_memory"]["mode"] == "with_memory"
