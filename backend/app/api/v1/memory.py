from fastapi import APIRouter, Query

from app.core.config import get_settings
from app.schemas.schemas import MemoryQueryResponse
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("/recall", response_model=MemoryQueryResponse)
async def recall_memory(
    query: str = Query(..., min_length=2),
    bank_id: str | None = Query(None),
):
    settings = get_settings()
    target_bank = bank_id or settings.hindsight_bank_id
    service = HindsightService()
    try:
        items = await service.recall_incidents(query=query, bank_id=target_bank)
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=True,
            results=items,
        )
    except HindsightUnavailableError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            results=[],
        )


@router.get("/reflect", response_model=MemoryQueryResponse)
async def reflect_memory(
    query: str = Query(..., min_length=2),
    bank_id: str | None = Query(None),
):
    settings = get_settings()
    target_bank = bank_id or settings.hindsight_bank_id
    service = HindsightService()
    try:
        reflection = await service.reflect_on_incidents(query=query, bank_id=target_bank)
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=True,
            reflection=reflection,
        )
    except HindsightUnavailableError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            reflection=None,
        )
