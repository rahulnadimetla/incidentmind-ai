# Band AI Desktop & 5-Agent Verification Guide

INCIDENTMIND uses **Band AI (`band-sdk`)** and **Band AI Desktop** for authentic `@mention`-routed multi-agent collaboration. Never claim local execution is Band AI—enable Band mode only with registered Band agent credentials.

## Step 1: Install Band AI Desktop & Register Agents
1. Download and sign in to **Band AI Desktop**.
2. Create 5 agents in Band AI and copy each agent's `agent_id` and `api_key` into `.env`:
   - `BAND_COMMANDER_AGENT_ID` / `BAND_COMMANDER_API_KEY`
   - `BAND_MEMORY_AGENT_ID` / `BAND_MEMORY_API_KEY`
   - `BAND_ANALYST_AGENT_ID` / `BAND_ANALYST_API_KEY`
   - `BAND_CRITIC_AGENT_ID` / `BAND_CRITIC_API_KEY`
   - `BAND_REPORTER_AGENT_ID` / `BAND_REPORTER_API_KEY`

## Step 2: Verify 2-Agent Communication First
Start only Agent 1 (Incident Commander) and Agent 2 (Memory Retrieval Agent) to verify live WebSocket connectivity and `@mention` routing inside Band Desktop:
```powershell
.\backend\.venv\Scripts\python.exe -m app.agents.band_workers --mode two-agents
```
(Run from `backend/` directory or with `PYTHONPATH=backend`.)

## Step 3: Expand to All 5 Specialist Agents
Once 2-agent handoffs appear cleanly in Band Desktop:
```powershell
.\backend\.venv\Scripts\python.exe -m app.agents.band_workers --mode all-five
```
Then toggle **"Use Band AI Room"** inside the INCIDENTMIND Investigation Workspace or Comparison Lab.
