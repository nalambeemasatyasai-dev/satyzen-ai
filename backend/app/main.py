"""Satyzen AI FastAPI Application Entrypoint."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.router import api_router
from app.core.config import get_settings
from app.core.database import engine
from app.core.logging import setup_logging
from app.services.scheduler.service import scheduler_manager

settings = get_settings()
setup_logging(debug=settings.debug)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Manage startup (database check + background scheduler) and clean shutdown."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("Database connection verified.")
        await scheduler_manager.start()
    except Exception as exc:
        logger.warning("Startup DB/Scheduler initialization deferred or failed: %s", exc)
    yield
    await scheduler_manager.shutdown()
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    description="Satyzen AI — Your AI. Your Work. Executed.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health", tags=["Health"])
async def health_check() -> dict:
    db_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.app_name,
        "database": "connected" if db_ok else "unavailable",
        "groq_configured": settings.is_groq_configured,
        "google_oauth_configured": settings.is_google_configured,
    }
