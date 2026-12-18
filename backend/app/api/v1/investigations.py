from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.workflow import GroqQuotaExhaustedError, StructuredOutputValidationError
from app.core.database import get_db
from app.schemas.schemas import (
    ComparisonOut,
    FeedbackCreate,
    FeedbackOut,
    InvestigationModeType,
    InvestigationOut,
)
from app.services import incident_service, investigation_service, learning_service
from app.services.learning_service import FeedbackValidationError


router = APIRouter(prefix="/investigations", tags=["investigations"])


@router.get("", response_model=list[InvestigationOut])
async def list_investigations(db: AsyncSession = Depends(get_db)):
    items = await investigation_service.list_all_investigations(db)
    return [InvestigationOut.model_validate(item) for item in items]


@router.get("/{investigation_id}", response_model=InvestigationOut)
async def get_investigation(investigation_id: str, db: AsyncSession = Depends(get_db)):
    inv = await investigation_service.get_investigation_by_id(db, investigation_id)
    if inv is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return InvestigationOut.model_validate(inv)


@router.post("/incidents/{incident_id}/investigate", response_model=InvestigationOut)
async def investigate_incident(
    incident_id: str,
    mode: InvestigationModeType = Query("with_memory"),
    use_band: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    incident = await incident_service.get_incident_detail(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    try:
        inv = await investigation_service.run_and_persist_investigation(
            db, incident=incident, mode=mode, use_band=use_band
        )
        return InvestigationOut.model_validate(inv)
    except GroqQuotaExhaustedError as exc:
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except StructuredOutputValidationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Investigation failed: {exc}") from exc


@router.post("/incidents/{incident_id}/compare", response_model=ComparisonOut)
async def compare_modes(
    incident_id: str,
    use_band: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    incident = await incident_service.get_incident_detail(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    try:
        return await investigation_service.run_memory_comparison(db, incident=incident, use_band=use_band)
    except GroqQuotaExhaustedError as exc:
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers) from exc
    except StructuredOutputValidationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Comparison failed: {exc}") from exc


@router.post("/{investigation_id}/feedback", response_model=FeedbackOut)
async def submit_feedback(
    investigation_id: str,
    payload: FeedbackCreate,
    db: AsyncSession = Depends(get_db),
):
    try:
        fb = await learning_service.submit_resolution_feedback(
            db, investigation_id=investigation_id, payload=payload
        )
        return FeedbackOut.model_validate(fb)
    except FeedbackValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
