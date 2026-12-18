from fastapi import APIRouter, Query

from app.core.config import get_settings
from app.schemas.schemas import MemoryQueryResponse
from app.services.hindsight_service import (
    HindsightQuotaExhaustedError,
    HindsightService,
    HindsightUnavailableError,
)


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
    except HindsightQuotaExhaustedError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            error_type="quota_exhausted",
            retry_after_seconds=exc.retry_after_seconds,
            results=[],
        )
    except HindsightUnavailableError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            error_type="unavailable",
            results=[],
        )
    except Exception as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=f"Internal recall error: {exc}",
            error_type="internal_error",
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
    except HindsightQuotaExhaustedError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            error_type="quota_exhausted",
            retry_after_seconds=exc.retry_after_seconds,
            reflection=None,
        )
    except HindsightUnavailableError as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=str(exc),
            error_type="unavailable",
            reflection=None,
        )
    except Exception as exc:
        return MemoryQueryResponse(
            bank_id=target_bank,
            query=query,
            available=False,
            error=f"Internal reflect error: {exc}",
            error_type="internal_error",
            reflection=None,
        )
