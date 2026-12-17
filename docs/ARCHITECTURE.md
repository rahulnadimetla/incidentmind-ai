# System Architecture

## 1. High-Level Overview

INCIDENTMIND is structured as a three-service local/cloud-ready platform:

1. **Frontend (`frontend/`)**: React 18 + TypeScript + Vite + Tailwind CSS + Recharts dashboard on `:5173` (with Vite `/api` proxy to `:8000` and `VITE_API_BASE_URL` support).
2. **Backend (`backend/`)**: FastAPI + SQLAlchemy Async + Pydantic v2 API server on `:8000`, orchestrating Groq/PydanticAI agents, Hindsight memory calls, Band AI room handoffs, and the human approval gate.
3. **Persistent Memory (`hindsight-api` on `:8888`)**: Official Hindsight server backed by embedded `pg0` (PostgreSQL + `pgvector`) or external PostgreSQL.

```mermaid
flowchart TB
    subgraph Client["Web Client (:5173)"]
        OV["Overview & KPIs"]
        IN["Incident Intake & Logs"]
        WS["Investigation Workspace + Approval Gate"]
        MI["Hindsight Memory Explorer"]
        AC["Agent Timeline"]
        CM["A/B Memory Comparison"]
        RP["Resolution Reports"]
    end

    subgraph FastAPI["FastAPI Backend (:8000 /api/v1)"]
        R_INC["/incidents"]
        R_INV["/investigations"]
        R_MEM["/memory"]
        R_ANA["/analytics"]
        R_HLT["/health"]
    end

    Client --> FastAPI

    R_INC --> DB[("SQLAlchemy Async\nSQLite / PostgreSQL")]
    R_INV --> WF["run_five_agent_workflow()"]
    R_INV --> GATE["submit_resolution_feedback()"]
    R_ANA --> DB
    R_MEM --> HS["HindsightService"]
    R_HLT --> DB
    R_HLT --> HS

    WF --> DB
    WF --> HS
    WF --> BAND["BandRoomBridge (band-sdk)"]
    WF --> GROQ["Groq API (openai/gpt-oss-20b)"]
    GATE --> HS
    HS --> HSERVER["Hindsight API (:8888 / pg0)"]
```

## 2. Backend Module Layout

```text
backend/app/
├── main.py                     # FastAPI app factory, CORS, lifespan DB init
├── core/
│   ├── config.py               # Pydantic Settings (.env loader)
│   └── database.py             # Async engine + session dependency
├── models/
│   └── models.py               # Incident, Investigation, AgentEvent, ResolutionFeedback
├── schemas/
│   └── schemas.py              # API request/response schemas
├── api/v1/
│   ├── health.py               # Real DB, Groq, Hindsight & Band health status
│   ├── incidents.py            # Create, upload logs, filter, status updates
│   ├── investigations.py       # Investigate (with/without memory), A/B compare, feedback
│   ├── memory.py               # Direct recall & reflect query endpoints
│   └── analytics.py            # Live KPIs, severity/category breakdown, A/B chart data
├── services/
│   ├── incident_service.py     # Incident CRUD & error signature extraction
│   ├── investigation_service.py# Investigation persistence & Mode A/B comparison
│   ├── hindsight_service.py    # hindsight-client retain/recall/reflect + health probe
│   ├── learning_service.py     # Engineer verification gate -> conditional Hindsight retain
│   └── analytics_service.py    # Aggregations over live Investigation & Feedback rows
└── agents/
    ├── schemas.py              # Typed Pydantic output contracts per agent
    ├── groq_agents.py          # Agent builders (openai/gpt-oss-20b, PromptedOutput, max_tokens)
    ├── workflow.py             # 5-agent orchestration, Critic revision, 429/TPD handling
    ├── band_bridge.py          # Band AI room creation, participant setup & @mention posts
    └── band_workers.py         # Band AI WebSocket workers (2-agent & 5-agent modes)
```

## 3. Data Model

- **`incidents`**: Tracks `incident_code` (`INC-YYYY-NNN`), `title`, `description`, `service_name`, `environment`, `category`, `severity`, `status`, `raw_logs`, `error_signature`, timestamps.
- **`investigations`**: Stores `mode` (`without_memory` or `with_memory`), `collaboration_backend` (`pydantic_ai_groq` or `band_ai_room`), `band_room_id`, `root_cause_summary`, `confidence_score`, `confidence_explanation`, `uncertainty_notes`, `evidence_json`, `recommended_steps_json`, `recalled_memories_json`, `hindsight_reflection`, `critic_verdict_json`, `final_report_markdown`, `duration_ms`.
- **`agent_events`**: Ordered step records (`step_order`, `agent_role`, `target_agent`, `event_type`, `transport`, `band_message_id`, `summary`, `payload_json`).
- **`resolution_feedback`**: Records engineer decision (`approved`, `modified`, `rejected`), confirmed root cause/steps, and retention tracking (`retained_in_hindsight`, `hindsight_bank_id`, `hindsight_retain_error`).

## 4. Safety & Honesty Guarantees

1. **No Synthetic Memory**: If Hindsight is offline, `/memory/*` returns explicit `503` unavailability and investigations record `hindsight_status = "unavailable"`.
2. **Human Verification Gate**: `HindsightService.retain_verified_resolution()` runs **only** when an engineer submits `approved` or `modified` feedback.
3. **No Fabricated AI Fallback**: When Groq quota (`429` / `TPD`) is exhausted, the backend raises `GroqQuotaExhaustedError` -> HTTP `429` with `Retry-After` and marks the investigation `failed` rather than returning synthetic conclusions.
4. **Live Telemetry Charts**: Dashboard metrics and Mode A vs. B bar charts in `OverviewPage` are computed directly from database queries in `analytics_service.py`.
