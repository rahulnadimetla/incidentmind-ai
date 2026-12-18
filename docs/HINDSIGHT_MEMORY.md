# Hindsight Persistent Memory Integration

INCIDENTMIND uses **Hindsight by Vectorize** (`hindsight-client` + local or remote `hindsight-api` server) as its persistent engineering memory layer in [`backend/app/services/hindsight_service.py`](../backend/app/services/hindsight_service.py).

## Why Local `hindsight-api` + `pg0`?

Cloud keys limited to inference-only scope return HTTP `403` on memory-bank CRUD/retain endpoints. Running the official local `hindsight-api` server (`hindsight-api-slim` + `pg0-embedded`) at `http://localhost:8888` provides full `retain`, `recall`, and `reflect` capabilities with persistent PostgreSQL (`pg0`) disk storage across server restarts, while still using Hindsight Inference for embeddings and cross-encoder reranking.

## Memory Lifecycle

```mermaid
flowchart LR
    INV["Incident Investigated"] --> GATE{"Engineer Decision"}
    GATE -->|"approved / modified"| RETAIN["Hindsight retain()\nbank: incidentmind-org"]
    GATE -->|"rejected"| AUDIT["Saved in SQLite/PG only\n(retained_in_hindsight=false)"]
    RETAIN --> PG[("Persistent pg0 Storage")]
    NEW["Future Similar Incident"] --> RECALL["Hindsight recall(limit=4)"]
    PG --> RECALL
    RECALL --> REFLECT["Hindsight reflect(budget='low')"]
    REFLECT --> RCA["Root Cause Analyst & Critic"]
```

## Implemented Operations

1. **Health Check (`check_health`)**:
   - Probes `GET {HINDSIGHT_BASE_URL}/health` (expecting HTTP `200` and `"healthy"`/`"ok"` status), plus `GET /v1/default/banks` if `HINDSIGHT_API_KEY` is configured.
   - Exposed via `GET /api/v1/health` and displayed in the frontend sidebar as **Online**, **Offline** (configured URL unreachable), or **Setup Req**.
2. **Retain (`retain_verified_resolution`)**:
   - Triggered **only** by `submit_resolution_feedback` (`learning_service.py`) on `approved` or `modified` decisions.
   - Stores incident code, title, service, category, severity, error signature, confirmed root cause, verified resolution steps, outcome notes, engineer name, timestamp, tags (`service:*`, `category:*`, `verified_resolution`), and metadata.
3. **Recall (`recall_incidents`)**:
   - Queries `client.recall(bank_id="incidentmind-org", query=...)` and slices up to `limit=4` ranked results for prompt injection (all recalled items remain inspectable in the UI).
4. **Reflect (`reflect_on_incidents`)**:
   - Calls `client.reflect(bank_id="incidentmind-org", query=query[:220], budget="mid", max_tokens=450, fact_types=["world", "experience"], exclude_mental_models=True)` so Reflect retrieves raw verified facts directly without burning extra LLM turns on observation/mental-model layers or halving `reflect_max_iterations`.
   - Fails fast when Groq daily quota (`TPD`) is exhausted; if `reflect` is skipped due to quota/unavailability during an investigation, `workflow.py` records the skip reason and preserves recalled facts directly.

## Persistence Across Restarts

With `HINDSIGHT_API_DATABASE_URL=pg0`, retained memories and semantic/temporal/causal links are persisted to disk by embedded PostgreSQL (`pg0`). Stopping and restarting `hindsight-api.exe` preserves all retained resolutions in `incidentmind-org`.
