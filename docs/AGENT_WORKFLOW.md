# Five-Agent Investigation Workflow

INCIDENTMIND executes a structured five-agent pipeline in [`backend/app/agents/workflow.py`](../backend/app/agents/workflow.py) with explicit typed schemas (`backend/app/agents/schemas.py`).

## Workflow Sequence

```mermaid
sequenceDiagram
    participant C as Agent 1: Incident Commander
    participant M as Agent 2: Memory Retriever (Hindsight)
    participant A as Agent 3: Root Cause Analyst
    participant V as Agent 4: Critic & Verifier
    participant R as Agent 5: Resolution Reporter

    C->>M: Triage signals + focused search query (@memory-retriever)
    alt mode == "with_memory"
        M->>M: Hindsight recall(limit=4) + reflect()
    else mode == "without_memory"
        M->>M: Skip Hindsight (Mode A baseline)
    end
    M->>A: Compact recalled snippets (<=4, <=300 chars) + reflection
    A->>V: Draft RCA (observed facts vs. historical facts vs. hypotheses)
    alt approved_for_reporting == false
        V->>A: Challenge unsupported claims (1 revision loop max)
        A->>V: Revised RCA draft
    end
    V->>R: Verified verdict + adjusted confidence
    R->>C: Concise Markdown report + human-approval-gated steps
```

## Agent Configurations & Token Budgets

All four LLM-backed agents use **`openai/gpt-oss-20b`** via `GroqModelSettings(max_tokens=..., groq_reasoning_effort="low", groq_service_tier="on_demand")` and `PromptedOutput(...)` with `retries=2` (configured in [`groq_agents.py`](../backend/app/agents/groq_agents.py)):

| Agent | Default Model | `max_tokens` | Prompt Controls |
| --- | --- | --- | --- |
| **Agent 1: Incident Commander** | `openai/gpt-oss-20b` | `450` | Description `<=300` chars; compact head+tail logs `<=1200` chars |
| **Agent 2: Memory Retrieval** | Hindsight API (`recall` + `reflect`) | `800` (`reflect`) | Top `4` recalled records; query `<=400` chars |
| **Agent 3: Root Cause Analyst** | `openai/gpt-oss-20b` | `1100` | Compact triage JSON; `<=4` memories (`<=300` chars each); reflection `<=400` chars |
| **Agent 4: Critic & Verifier** | `openai/gpt-oss-20b` | `600` | Logs `<=700` chars; `<=3` memories; unindented draft JSON |
| **Agent 5: Resolution Reporter** | `openai/gpt-oss-20b` | `1200` | `<=250` word Markdown; omits redundant raw logs and `recommended_steps` from input |

> No automatic fallback to `openai/gpt-oss-120b` is performed anywhere in the codebase.

## Rate-Limit (`429`) & Daily Quota (`TPD`) Handling

[`_run_agent_with_rate_limit_retry`](../backend/app/agents/workflow.py) separates transient per-minute saturation from daily quota exhaustion:

- **Transient `TPM` / `429` (`Retry-After <= 60s`)**: Reads HTTP `Retry-After` headers or parses Groq's `try again in Xs` string, awaits backoff sleep asynchronously, and retries up to 3 attempts.
- **Daily `TPD` Exhaustion (`tokens per day` / `TPD` / `Retry-After > 60s`)**: Fails fast without sleeping in retry loops, raising `GroqQuotaExhaustedError` mapped to **HTTP `429`** with the `Retry-After` header in [`investigations.py`](../backend/app/api/v1/investigations.py).
- **Frontend Quota Banner**: Both [`InvestigationWorkspacePage.tsx`](../frontend/src/pages/InvestigationWorkspacePage.tsx) and [`ComparisonPage.tsx`](../frontend/src/pages/ComparisonPage.tsx) detect quota/429 responses and clearly explain that the run stopped without fabricating conclusions.

## Band AI Room Handoffs

When `use_band=true`, [`BandRoomBridge`](../backend/app/agents/band_bridge.py) creates a room per incident, ensures all 5 agents are participants, and posts every handoff via Band AI REST (`@memory-retriever`, `@root-cause-analyst`, `@critic-verifier`, `@resolution-reporter`, `@incident-commander`). Each recorded `AgentEvent` preserves the real `band_message_id`.
