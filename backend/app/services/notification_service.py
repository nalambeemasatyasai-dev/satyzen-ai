"""Persistent in-app notification service."""
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution import Notification
from app.models.user import User


async def dispatch_notification(
    db: AsyncSession,
    user: User,
    title: str,
    message: str,
    level: str = "info",
    workflow_id: Optional[uuid.UUID] = None,
    execution_id: Optional[uuid.UUID] = None,
) -> list[Notification]:
    """Persist an in-app notification for the user."""
    in_app = Notification(
        user_id=user.id,
        workflow_id=workflow_id,
        execution_id=execution_id,
        channel="in_app",
        title=title[:200],
        message=message,
        level=level,
        delivery_status="delivered",
    )
    db.add(in_app)
    await db.flush()
    return [in_app]
