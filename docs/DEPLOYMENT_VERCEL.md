# Deploying INCIDENTMIND Frontend to Vercel

This guide explains how to deploy the **React + Vite + TypeScript** frontend (`frontend/`) from `https://github.com/rahulnadimetla/incidentmind-ai` to your personal Vercel account while communicating with a separately hosted FastAPI backend.

---

## 1. Architecture & Environment Separation

- **Frontend (Vercel)**: Serves static production assets built from `frontend/` (`dist/`), routed via [`frontend/vercel.json`](../frontend/vercel.json) with React Router SPA fallback (`/(.*) -> /index.html`).
- **Backend (Separate Host)**: Runs FastAPI (`backend/`), Groq API, Band AI five-agent integration, and Hindsight persistent memory (`hindsight-api`).
- **Security**: Only `VITE_API_BASE_URL` is configured on Vercel. Never place `GROQ_API_KEY`, `HINDSIGHT_API_KEY`, `BAND_*_API_KEY`, or `DATABASE_URL` in Vercel frontend environment variables.

---

## 2. Vercel Dashboard Settings

1. Log in to your **personal Vercel dashboard** and click **Add New... -> Project**.
2. Import your GitHub repository: `rahulnadimetla/incidentmind-ai`.
3. Configure **Project Settings**:
   - **Root Directory**: `frontend`
   - **Framework Preset**: `Vite`
   - **Build Command**: `npm run build` (runs `tsc -b && vite build`)
   - **Output Directory**: `dist`
4. Under **Environment Variables**, add:
   - **Name**: `VITE_API_BASE_URL`
   - **Value**: `https://<your-hosted-fastapi-domain>/api/v1` (must use **HTTPS** so browser requests from Vercel are not blocked as mixed content)
   - Apply to **Production** and **Preview**.
5. Click **Deploy**.

> **Note:** Local development (`cd frontend && npm run dev`) continues using `http://localhost:8000/api/v1` automatically when `VITE_API_BASE_URL` is unset on `localhost`. On deployed non-localhost domains, `VITE_API_BASE_URL` is required so the browser never attempts to call `localhost:8000`.

---

## 3. Configuring the Separately Hosted FastAPI Backend

On the host running your FastAPI backend (e.g., Render, Railway, Fly.io, Cloud Run, or a reverse-proxied VM):

1. Set CORS to allow your Vercel domain(s):
   ```env
   CORS_ORIGINS=https://<your-project>.vercel.app
   CORS_ORIGIN_REGEX=https://.*\.vercel\.app
   ```
   *(If you attach a custom domain, add it to `CORS_ORIGINS` separated by commas.)*
2. Ensure HTTPS is enabled on the backend URL and configure the required backend environment variables (`GROQ_API_KEY`, `HINDSIGHT_BASE_URL`, `HINDSIGHT_BANK_ID`, `BAND_*`, `DATABASE_URL`).
3. Keep Hindsight reachable from the FastAPI backend host (`HINDSIGHT_BASE_URL`).

---

## 4. Post-Deploy Verification Checklist

1. Open `https://<your-project>.vercel.app` and check the **System Integrations** sidebar (`Database`, `Groq LLM`, `Hindsight Memory`, `Band AI (5 Agents)`).
2. Refresh sub-routes directly (e.g. `/incidents`, `/workspace`, `/memory`, `/comparison`, `/reports`) to confirm `frontend/vercel.json` SPA rewrites work without 404s.
3. Inspect browser DevTools Network tab to confirm API requests target `https://<your-hosted-fastapi-domain>/api/v1/...` with status `200` and no CORS errors.
