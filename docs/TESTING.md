# Testing & Verification Guide

## 1. Backend Automated Test Suite (`pytest`)

Run the unit and API integration tests (uses isolated temporary SQLite databases via `backend/tests/conftest.py` and mocks workflow LLM calls where appropriate; `test_hindsight_live.py` is skipped unless `HINDSIGHT_LIVE_TEST=1`):

```powershell
.\backend\.venv\Scripts\pytest.exe backend\tests -v
```

### Test Inventory

| Test File | Coverage |
| --- | --- |
| `backend/tests/test_api_validation.py` | 404 incident handling, status transitions, graceful `503` when Hindsight is unavailable |
| `backend/tests/test_comparison_mode.py` | Mode A (`without_memory`) vs. Mode B (`with_memory`) execution on identical logs and confidence delta |
| `backend/tests/test_health_and_band_config.py` | `/api/v1/health` reporting and honest `400` failure when Band credentials are absent |
| `backend/tests/test_incidents_api.py` | Incident creation, log upload, listing/filtering, and `/analytics/overview` DB counts |
| `backend/tests/test_learning_gate.py` | Human approval gate: `approved`/`modified` retain in Hindsight, `rejected` does not |
| `backend/tests/test_workflow_pipeline.py` | 5-agent workflow with Critic revision loop, log/memory compaction, `429`/TPD retry vs. fast-fail, `openai/gpt-oss-20b` defaults, and HTTP `429` + `Retry-After` API response |
| `backend/tests/test_hindsight_live.py` | Live Hindsight `/health`, `retain()`, `recall()`, and `reflect()` against `http://localhost:8888` |

## 2. Live Hindsight Integration Test

With `hindsight-api.exe` running on `http://localhost:8888` and active Groq quota:

```powershell
$env:HINDSIGHT_LIVE_TEST="1"
.\backend\.venv\Scripts\pytest.exe backend\tests\test_hindsight_live.py -v
```

## 3. Frontend TypeScript Check & Production Build

```powershell
cd frontend
npm run build
```

This runs `tsc -b` followed by `vite build`, verifying TypeScript strict compilation and bundle generation into `frontend/dist/`.

## 4. Secret Hygiene & Git Tracking Check

```powershell
# Confirm .env and local .db files are ignored and untracked
git status --short
git ls-files | Select-String -Pattern "\.env$|\.db$"
```
