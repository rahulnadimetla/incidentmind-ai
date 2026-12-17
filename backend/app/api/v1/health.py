from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.schemas import HealthStatusOut
from app.services.hindsight_service import HindsightService


router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthStatusOut)
async def health_check(db: AsyncSession = Depends(get_db)):
    settings = get_settings()

    db_ok = False
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    hindsight_ok, hindsight_err = await HindsightService().check_health()

    return HealthStatusOut(
        status="ok" if db_ok else "degraded",
        database_connected=db_ok,
        groq_configured=bool(settings.groq_api_key and not settings.groq_api_key.startswith("gsk_your_")),
        hindsight_reachable=hindsight_ok,
        hindsight_url=settings.hindsight_base_url,
        hindsight_error=hindsight_err,
        band_configured=settings.band_configured,
        band_two_agent_configured=settings.band_two_agent_configured,
        band_rest_url=settings.band_rest_url,
    )
