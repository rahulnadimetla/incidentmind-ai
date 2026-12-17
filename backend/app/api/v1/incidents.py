from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.schemas import (
    IncidentCreate,
    IncidentDetailOut,
    IncidentOut,
    IncidentStatusUpdate,
    SeverityType,
)
from app.services import incident_service


router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.post("", response_model=IncidentOut, status_code=201)
async def create_incident(payload: IncidentCreate, db: AsyncSession = Depends(get_db)):
    incident = await incident_service.create_incident(db, payload)
    return IncidentOut.model_validate(incident)


@router.post("/upload", response_model=IncidentOut, status_code=201)
async def create_incident_with_log_file(
    title: str = Form(...),
    description: str = Form(""),
    service_name: str = Form(...),
    environment: str = Form("production"),
    category: str = Form("database"),
    severity: SeverityType = Form("high"),
    raw_logs: str = Form(""),
    log_file: UploadFile | None = File(None),
    db: AsyncSession = Depends(get_db),
):
    combined_logs = raw_logs.strip()
    if log_file is not None:
        raw_bytes = await log_file.read()
        file_text = raw_bytes.decode("utf-8", errors="replace").strip()
        combined_logs = f"{combined_logs}\n{file_text}".strip() if combined_logs else file_text

    payload = IncidentCreate(
        title=title,
        description=description,
        service_name=service_name,
        environment=environment,
        category=category,
        severity=severity,
        raw_logs=combined_logs,
    )
    incident = await incident_service.create_incident(db, payload)
    return IncidentOut.model_validate(incident)


@router.get("", response_model=list[IncidentOut])
async def list_incidents(
    status: str | None = Query(None),
    severity: str | None = Query(None),
    category: str | None = Query(None),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    incidents = await incident_service.list_incidents(
        db, status=status, severity=severity, category=category, search=search
    )
    return [IncidentOut.model_validate(item) for item in incidents]


@router.get("/{incident_id}", response_model=IncidentDetailOut)
async def get_incident(incident_id: str, db: AsyncSession = Depends(get_db)):
    incident = await incident_service.get_incident_detail(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return IncidentDetailOut.model_validate(incident)


@router.patch("/{incident_id}/status", response_model=IncidentOut)
async def update_status(
    incident_id: str,
    payload: IncidentStatusUpdate,
    db: AsyncSession = Depends(get_db),
):
    incident = await incident_service.get_incident_detail(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    updated = await incident_service.update_incident_status(db, incident, payload.status)
    return IncidentOut.model_validate(updated)
