# INCIDENTMIND Local Development Launcher (Backend + Frontend)
Write-Host "Starting INCIDENTMIND FastAPI Backend on http://localhost:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\..'; .\backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --port 8000"

Write-Host "Starting INCIDENTMIND React Frontend on http://localhost:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\..\frontend'; npm run dev"
