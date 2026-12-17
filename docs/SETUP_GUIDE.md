# Setup Guide

This guide walks through setting up INCIDENTMIND locally on Windows (PowerShell) or macOS/Linux.

## 1. Prerequisites

- **Python** 3.11+ (tested on Python 3.13)
- **Node.js** 18+ and `npm`
- **Groq API Key** (`GROQ_API_KEY`)
- **Hindsight Inference API Key** (optional if using local embeddings, or `HINDSIGHT_API_EMBEDDINGS_PROVIDER=hindsight` with `HINDSIGHT_INFERENCE_API_KEY`)
- **Band AI Desktop** + 5 registered agent UUIDs and API keys (for live Band AI collaboration)

## 2. Install Backend Dependencies

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install --upgrade pip
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

This installs FastAPI, SQLAlchemy Async, PydanticAI (`pydantic-ai-slim[groq]`), `hindsight-client`, `hindsight-api-slim`, `pg0-embedded`, and `band-sdk`.

## 3. Install Frontend Dependencies

```powershell
cd frontend
npm install
cd ..
```

## 4. Configure Environment (`.env`)

Copy `.env.example` to `.env` in the repository root (`d:\IncidentMind\.env` or project root):

```powershell
copy .env.example .env
```

Set at minimum:

```env
GROQ_API_KEY=gsk_...
GROQ_MODEL=openai/gpt-oss-20b
GROQ_FAST_MODEL=openai/gpt-oss-20b

HINDSIGHT_BASE_URL=http://localhost:8888
HINDSIGHT_API_KEY=
HINDSIGHT_BANK_ID=incidentmind-org
HINDSIGHT_API_DATABASE_URL=pg0
HINDSIGHT_API_LLM_PROVIDER=groq
HINDSIGHT_API_LLM_API_KEY=gsk_...
HINDSIGHT_API_LLM_MODEL=qwen/qwen3.8-27b
HINDSIGHT_API_LLM_GROQ_SERVICE_TIER=on_demand
HINDSIGHT_API_REFLECT_LLM_PROVIDER=groq
HINDSIGHT_API_REFLECT_LLM_API_KEY=gsk_...
HINDSIGHT_API_REFLECT_LLM_MODEL=openai/gpt-oss-20b
HINDSIGHT_API_REFLECT_LLM_GROQ_SERVICE_TIER=on_demand
```

If using Hindsight inference embeddings/reranker with the local server:

```env
HINDSIGHT_API_EMBEDDINGS_PROVIDER=hindsight
HINDSIGHT_API_EMBEDDINGS_HINDSIGHT_API_KEY=<your_hindsight_inference_key>
HINDSIGHT_API_RERANKER_PROVIDER=hindsight
HINDSIGHT_API_RERANKER_HINDSIGHT_API_KEY=<your_hindsight_inference_key>
```

For Band AI Desktop collaboration, fill in `BAND_*_AGENT_ID` and `BAND_*_API_KEY` for all 5 specialist agents (see [`band-desktop-setup.md`](band-desktop-setup.md)).

> **Security Reminder**: Never commit `.env` or any file containing real API keys. `.gitignore` explicitly blocks `.env` and `.env.*` (except `.env.example`).

## 5. Run the Three Services

Open three terminals in the repository root:

1. **Terminal 1 — Hindsight API Server (`http://localhost:8888`)**:
   ```powershell
   .\backend\.venv\Scripts\hindsight-api.exe --host 127.0.0.1 --port 8888
   ```
   Wait until `http://localhost:8888/health` returns `{"status":"healthy",...}`.

2. **Terminal 2 — FastAPI Backend (`http://localhost:8000`)**:
   ```powershell
   .\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --port 8000
   ```

3. **Terminal 3 — React Dashboard (`http://localhost:5173`)**:
   ```powershell
   cd frontend
   npm run dev
   ```

4. *(Optional)* **Terminal 4 — Band AI WebSocket Workers**:
   ```powershell
   $env:PYTHONPATH="backend"
   .\backend\.venv\Scripts\python.exe -m app.agents.band_workers --mode all-five
   ```

## 6. Create / Verify the `incidentmind-org` Bank

```powershell
.\backend\.venv\Scripts\python.exe -c "import httpx; r=httpx.put('http://localhost:8888/v1/default/banks/incidentmind-org', json={'name':'INCIDENTMIND Organization Memory'}); print(r.status_code, r.text)"
```
