from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import analytics, health, incidents, investigations, memory
from app.core.config import get_settings
from app.core.database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="INCIDENTMIND API",
        version="0.1.0",
        description="AI-Powered Self-Learning Incident Response Intelligence System",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    prefix = "/api/v1"
    app.include_router(health.router, prefix=prefix)
    app.include_router(incidents.router, prefix=prefix)
    app.include_router(investigations.router, prefix=prefix)
    app.include_router(memory.router, prefix=prefix)
    app.include_router(analytics.router, prefix=prefix)
    return app


app = create_app()
