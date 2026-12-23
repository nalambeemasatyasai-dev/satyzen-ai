"""Top-level API v1 router aggregating all modular feature routes."""
from fastapi import APIRouter

from app.api.routes import activity, auth, calendar, chat, gmail, integrations, mcp, models, tasks, workflows

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(models.router)
api_router.include_router(chat.router)
api_router.include_router(gmail.router)
api_router.include_router(calendar.router)
api_router.include_router(workflows.router)
api_router.include_router(tasks.router)
api_router.include_router(integrations.router)
api_router.include_router(mcp.router)
api_router.include_router(activity.router)
