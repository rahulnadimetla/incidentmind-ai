# INCIDENTMIND

**AI-Powered Self-Learning Incident Response Intelligence System**  
*Hack with Hyderabad 4.0 — Theme: AI Agents That Learn Using Hindsight*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Backend: FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%7C%20Python%203.11%2B-009688.svg)](backend/pyproject.toml)
[![Frontend: React + Vite](https://img.shields.io/badge/Frontend-React%2018%20%7C%20Vite%20%7C%20Tailwind-6366f1.svg)](frontend/package.json)

INCIDENTMIND helps software engineering and SRE teams investigate recurring production incidents by recalling verified historical root causes and fixes via **Hindsight by Vectorize**, coordinating **five specialist AI agents** over **Band AI**, and enforcing a **human-in-the-loop verification gate** before storing confirmed resolutions back into persistent memory.

---

## Problem Statement

Modern engineering teams repeatedly lose hours re-investigating recurring production outages (connection pool exhaustion, lock contention, auth/JWKS storms, gateway timeouts). Stateless AI assistants analyze every incident from scratch—missing institutional knowledge from past incidents and risking hallucinations when unverified suggestions are treated as proven fixes.

## Our Solution

INCIDENTMIND combines persistent agent memory (**Hindsight**), real multi-agent verification (**Band AI** + **Groq / PydanticAI**), and strict epistemic guardrails:

- **Never starts from zero**: Every investigation recalls relevant prior incidents and synthesizes patterns across sessions with Hindsight `recall()` and `reflect()`.
- **Adversarial verification**: A dedicated Critic & Verification agent challenges unsupported leaps before a final report is generated.
- **Proof of memory impact**: Side-by-side **Mode A (Without Hindsight Memory)** vs. **Mode B (With Hindsight Memory)** runs on identical logs show measurable differences in evidence and remediation steps.
- **Human-gated learning**: Only engineer-approved or modified outcomes are written to Hindsight via `retain()`. Rejected AI hypotheses are stored in the audit database with `retained_in_hindsight = false`.

---

## Key Features

- **Incident Management**: Create incidents, upload `.log`/`.txt` files, categorize, assign severity (`critical`, `high`, `medium`, `low`), and track lifecycle statuses (`open`, `investigating`, `awaiting_approval`, `resolved`, `closed`).
- **Hindsight Persistent Memory**: Real `retain()`, `recall()`, and `reflect()` integration against `hindsight-api` (`http://localhost:8888`) backed by persistent `pg0` / PostgreSQL storage across server restarts.
- **Five Specialist AI Agents**: Real `@mention` room handoffs via Band AI REST/WebSocket (`use_band=true`) or local PydanticAI + Groq execution (`use_band=false`).
- **Root Cause Analysis & Epistemic Hygiene**: Separates `observed_fact` (current logs), `historical_verified` (Hindsight matches), and `hypothesis`, with transparent confidence and uncertainty explanations.
- **Memory Impact Comparison Lab**: Runs identical incidents through Mode A and Mode B, displaying confidence deltas, retrieved memories, and recommendation differences.
- **Human Approval Gate**: Approve, modify, or reject AI recommendations before retaining confirmed resolutions in Hindsight.
- **Enterprise SaaS Dashboard**: Dark-mode React + Tailwind + Recharts UI with live integration health (`Database`, `Groq LLM`, `Hindsight Memory`, `Band AI (5 Agents)`), KPI metrics, severity charts, Mode A vs. B comparisons, memory explorer, agent timeline, and Markdown resolution reports.

---

## System Architecture

```mermaid
flowchart LR
    UI["React 18 + Vite + Tailwind + Recharts Dashboard (:5173)"] -->|"REST /api/v1"| API["FastAPI Backend (:8000)"]

    subgraph Backend["FastAPI Services & Pipeline"]
        INC["Incident & Analytics Services"]
        WF["5-Agent Workflow Engine (workflow.py)"]
        GATE["Human Verification Gate (learning_service.py)"]
    end

    API --> INC
    API --> WF
    API --> GATE

    INC --> DB[("SQLite / PostgreSQL\nincidentmind.db")]
    WF --> DB
    GATE --> DB

    WF <-->|"recall / reflect"| HS["Hindsight API Server (:8888)\nPersistent pg0 / PostgreSQL"]
    GATE -->|"retain (approved / modified only)"| HS

    WF <-->|"@mention room handoffs"| BAND["Band AI + Band Desktop"]
    WF <-->|"Structured reasoning (openai/gpt-oss-20b)"| GROQ["Groq API"]
    HS <-->|"Fact extraction & reflect synthesis"| GROQ
```

Detailed architecture and database schema documentation: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## Five Specialist AI Agents

| Agent | Role | Responsibility |
| --- | --- | --- |
| **1. Incident Commander** | `incident_commander` | Triages logs, extracts concrete error signals, formulates memory search query, hands off to `@memory-retriever`. |
| **2. Memory Retrieval Agent** | `memory_retriever` | Executes Hindsight `recall()` and `reflect()` against the `incidentmind-org` bank; passes verified precedent to `@root-cause-analyst`. |
| **3. Root Cause Analyst** | `root_cause_analyst` | Correlates log evidence with Hindsight history, separating observed facts from hypotheses and proposing troubleshooting steps. |
| **4. Critic & Verification Agent** | `critic_verifier` | Challenges unsupported claims or unverified remedies; triggers up to one Analyst revision loop when major gaps are found. |
| **5. Resolution & Reporting Agent** | `resolution_reporter` | Generates the executive Markdown report, highlights applied historical lessons, and enforces engineer approval flags. |

See [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) for the full state machine, revision loop, and HTTP `429` quota/rate-limit safeguards.

---

## Hindsight Persistent Memory Integration

INCIDENTMIND uses the official `hindsight-client` SDK against `hindsight-api`:

- **Retain**: [`HindsightService.retain_verified_resolution()`](backend/app/services/hindsight_service.py) writes confirmed incident resolutions exclusively after engineer `approved` or `modified` feedback.
- **Recall**: [`HindsightService.recall_incidents()`](backend/app/services/hindsight_service.py) retrieves top historical matches using semantic, BM25, graph, and temporal retrieval + cross-encoder reranking.
- **Reflect**: [`HindsightService.reflect_on_incidents()`](backend/app/services/hindsight_service.py) synthesizes recurring root causes and verified fixes across retained incidents.

See [docs/HINDSIGHT_MEMORY.md](docs/HINDSIGHT_MEMORY.md) for bank structure, token budgeting, and persistence verification.

---

## Band AI Multi-Agent Collaboration

- [`BandRoomBridge`](backend/app/agents/band_bridge.py) uses the official `band-sdk` REST client to create per-incident rooms, add all 5 specialist agents, and post `@mention` handoff messages returned with real `band_message_id` identifiers.
- [`band_workers.py`](backend/app/agents/band_workers.py) runs WebSocket workers (`--mode two-agents` or `--mode all-five`) for live Band AI Desktop visibility.
- Setup guide: [docs/band-desktop-setup.md](docs/band-desktop-setup.md).

---

## Technology Stack

- **Frontend**: React 18, TypeScript, Vite, Tailwind CSS, Recharts, React Router, Lucide React
- **Backend**: Python 3.11+, FastAPI, Pydantic v2, PydanticAI (`pydantic-ai-slim[groq]`), SQLAlchemy Async (`aiosqlite` / `asyncpg`), `httpx`
- **AI Inference**: Groq API (`openai/gpt-oss-20b` for agents and `reflect`, `qwen/qwen3.8-27b` for Hindsight extraction/consolidation)
- **Persistent Memory**: Hindsight by Vectorize (`hindsight-client`, `hindsight-api-slim`, `pg0-embedded`)
- **Multi-Agent Collaboration**: Band AI (`band-sdk[pydantic_ai]`, Band AI Desktop)

---

## Installation & Configuration

Full step-by-step instructions are in [docs/SETUP_GUIDE.md](docs/SETUP_GUIDE.md).

```powershell
# 1. Clone and enter the workspace
git clone <your-repo-url>
cd incidentmind-ai

# 2. Backend virtual environment & dependencies
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 3. Frontend dependencies
cd frontend
npm install
cd ..

# 4. Create local environment file (never commit .env!)
copy .env.example .env
```

Edit `.env` with your real `GROQ_API_KEY`, Hindsight settings (`HINDSIGHT_BASE_URL=http://localhost:8888`, `HINDSIGHT_BANK_ID=incidentmind-org`), and Band AI agent IDs/keys.

---

## Running the Application

Start all three services in separate terminals from the repository root (`d:\IncidentMind` or `incidentmind-ai/`):

1. **Hindsight Persistent Memory Server (`http://localhost:8888`)**:
   ```powershell
   .\backend\.venv\Scripts\hindsight-api.exe --host 127.0.0.1 --port 8888
   ```
2. **FastAPI Backend (`http://localhost:8000`)**:
   ```powershell
   .\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --port 8000
   ```
3. **React + Vite Dashboard (`http://localhost:5173`)**:
   ```powershell
   cd frontend
   npm run dev
   ```

---

## Testing

```powershell
# Backend unit & API tests (10 tests; live Hindsight test skipped unless HINDSIGHT_LIVE_TEST=1)
.\backend\.venv\Scripts\pytest.exe backend\tests -v

# Backend live Hindsight integration test (requires running hindsight-api on :8888)
$env:HINDSIGHT_LIVE_TEST="1"
.\backend\.venv\Scripts\pytest.exe backend\tests\test_hindsight_live.py -v

# Frontend TypeScript check & production build
cd frontend
npm run build
```

See [docs/TESTING.md](docs/TESTING.md) for detailed test coverage and validation checks.

---

## Demo Workflow

1. Submit **Incident #1** using [`sample_incidents/incident_1_pool_exhaustion.log`](sample_incidents/incident_1_pool_exhaustion.log) (`Database Connection Pool Exhaustion`, `Payment Service`).
2. Run **Investigate with Hindsight** (enable **Use Band AI Room** if Band credentials are configured).
3. In the **Engineer Verification & Human Approval Gate**, confirm the root cause (unindexed `settlement_batches` query exhausting `HikariPool-1`) and fix (`idx_settlement_status`, `idleTimeout=30000ms`), then click **Confirm Verification & Retain in Hindsight**.
4. Submit **Incident #2** using [`sample_incidents/incident_2_connection_timeout.log`](sample_incidents/incident_2_connection_timeout.log) (`Database Connection Timeout`, `Payment Service`).
5. Open **Memory Comparison** and run **Mode A (Without Hindsight)** vs. **Mode B (With Hindsight)** to inspect recalled memories, synthesized reflection, and improved troubleshooting steps.
6. Restart `hindsight-api.exe` and query **Hindsight Memory Insights** to verify persistent recall across server restarts.

---

## Documentation & Community

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Five-Agent Workflow & Rate-Limit Safeguards](docs/AGENT_WORKFLOW.md)
- [Hindsight Memory Integration](docs/HINDSIGHT_MEMORY.md)
- [Setup Guide](docs/SETUP_GUIDE.md)
- [Vercel Frontend Deployment Guide](docs/DEPLOYMENT_VERCEL.md)
- [Testing & Verification Guide](docs/TESTING.md)
- [Band AI Desktop Setup](docs/band-desktop-setup.md)
- [Demo Script](docs/demo-script.md) | [Judge Q&A](docs/judge-qa.md) | [Team Deliverables](docs/team-deliverables.md)
- [Screenshots & Demo Media](docs/screenshots/README.md)
- [Contributing Guidelines](CONTRIBUTING.md)
- [MIT License](LICENSE)

## Future Improvements

- Automated webhook intake from PagerDuty, Opsgenie, Sentry, and Prometheus Alertmanager.
- Multi-tenant organization memory banks with role-based access control.
- Read-only telemetry tool integrations (PostgreSQL `EXPLAIN ANALYZE`, Kubernetes pod events) gated behind human approval.
- Exportable PDF/Slack post-incident review bundles.
