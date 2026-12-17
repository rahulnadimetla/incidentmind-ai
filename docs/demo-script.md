# Live Hackathon Demo Script (Hack with Hyderabad 4.0)

## Goal
Prove cross-session self-learning with **Hindsight by Vectorize** and multi-agent collaboration with **Band AI**.

## Step 1 — First Incident (Cold Memory)
1. Open **Incident Management** → click **Load Scenario 1: Pool Exhaustion** (`Database Connection Pool Exhaustion` on `Payment Service`).
2. Submit → open **Investigation Workspace** → click **Investigate with Hindsight**.
3. Show that Hindsight returns `0` historical matches (honest baseline).
4. In **Engineer Verification & Learning Gate**, select **Approved**, confirm actual root cause (`Unindexed query on settlement_batches held HikariPool connections`) and resolution (`Added idx_settlement_status and tuned idleTimeout=30s`), and click **Confirm Verification & Retain in Hindsight**.

## Step 2 — Restart Backend (Prove Cross-Session Persistence)
1. Stop FastAPI (`Ctrl+C`) and restart `uvicorn`.
2. Open **Hindsight Memory** page and query `Database connection timeout payment service` → show `recall()` and `reflect()` retrieve Incident #1 after restart!

## Step 3 — Second Incident & Memory Impact Comparison
1. Open **Incident Management** → click **Load Scenario 2: Connection Timeout** (`Database Connection Timeout` on `Payment Service`).
2. Open **Memory Comparison** → select Incident #2 → click **Run Mode A vs Mode B**.
3. Show side-by-side:
   - **Mode A (Without Memory)**: Lower confidence, generic DB triage.
   - **Mode B (With Hindsight)**: Recalls Incident #1, cites `settlement_batches` lock precedent, Critic verifies evidence, Resolution Agent recommends targeted verification steps.
4. Show **Agent Collaboration** timeline and **Band Desktop** room transcript.
