from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.schemas import OverviewAnalyticsOut
from app.services.analytics_service import get_overview_analytics


router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", response_model=OverviewAnalyticsOut)
async def overview_analytics(db: AsyncSession = Depends(get_db)):
    return await get_overview_analytics(db)
