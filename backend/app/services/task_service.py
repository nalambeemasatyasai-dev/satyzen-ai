"""Task management business logic, overdue detection, and deadline reminders."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task
from app.models.user import User
from app.schemas.task import TaskCreateRequest, TaskResponse, TaskUpdateRequest
from app.services.notification_service import dispatch_notification


def serialize_task(task: Task) -> TaskResponse:
    now = datetime.now(timezone.utc)
    due = task.due_at
    if due and due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    normalized_status = "pending" if task.status == "todo" else task.status
    is_overdue = bool(due and due < now and normalized_status not in ("completed", "cancelled"))
    return TaskResponse(
        id=task.id,
        workflow_id=task.workflow_id,
        title=task.title,
        description=task.description,
        status=normalized_status,
        priority=task.priority,
        due_at=task.due_at,
        is_overdue=is_overdue,
        completed_at=task.completed_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


async def list_tasks(
    db: AsyncSession,
    user_id: uuid.UUID,
    status_filter: Optional[str] = None,
    overdue_only: bool = False,
) -> list[TaskResponse]:
    q = select(Task).where(Task.user_id == user_id).order_by(Task.created_at.desc())
    if status_filter and status_filter != "all":
        if status_filter in ("pending", "todo"):
            q = q.where(Task.status.in_(["pending", "todo"]))
        else:
            q = q.where(Task.status == status_filter)
    result = await db.execute(q)
    tasks = [serialize_task(t) for t in result.scalars().all()]
    if overdue_only:
        tasks = [t for t in tasks if t.is_overdue]
    return tasks


async def create_task(
    db: AsyncSession,
    user_id: uuid.UUID,
    data: TaskCreateRequest,
) -> Task:
    task = Task(
        user_id=user_id,
        workflow_id=data.workflow_id,
        title=data.title.strip(),
        description=data.description.strip(),
        priority=data.priority,
        due_at=data.due_at,
        status="pending",
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task


async def update_task(
    db: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    data: TaskUpdateRequest,
) -> Optional[Task]:
    q = await db.execute(select(Task).where(Task.id == task_id, Task.user_id == user_id))
    task = q.scalar_one_or_none()
    if not task:
        return None

    if data.title is not None:
        task.title = data.title.strip()
    if data.description is not None:
        task.description = data.description.strip()
    if data.priority is not None:
        task.priority = data.priority
    if data.due_at is not None:
        task.due_at = data.due_at
    if data.status is not None:
        task.status = data.status
        if data.status == "completed" and not task.completed_at:
            task.completed_at = datetime.now(timezone.utc)
        elif data.status != "completed":
            task.completed_at = None

    await db.commit()
    await db.refresh(task)
    return task


async def delete_task(db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> bool:
    q = await db.execute(select(Task).where(Task.id == task_id, Task.user_id == user_id))
    task = q.scalar_one_or_none()
    if not task:
        return False
    await db.delete(task)
    await db.commit()
    return True


async def notify_upcoming_or_overdue_tasks(db: AsyncSession) -> int:
    """Background check: notify users once per due/overdue task that hasn't been reminded recently."""
    now = datetime.now(timezone.utc)
    q = await db.execute(
        select(Task, User)
        .join(User, User.id == Task.user_id)
        .where(
            Task.status.in_(["pending", "todo", "in_progress"]),
            Task.due_at.is_not(None),
            Task.reminded_at.is_(None),
        )
    )
    count = 0
    for task, user in q.all():
        due = task.due_at
        if due and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        if not due:
            continue
        seconds_left = (due - now).total_seconds()
        # Trigger reminder if overdue OR due within the next 60 minutes
        if seconds_left <= 3600:
            is_overdue = seconds_left < 0
            title = f"{'Overdue Task' if is_overdue else 'Upcoming Task Deadline'}: {task.title}"
            msg = (
                f"Task '{task.title}' (priority: {task.priority}) "
                f"{'was due at' if is_overdue else 'is due at'} {due.isoformat()}."
            )
            await dispatch_notification(
                db=db,
                user=user,
                title=title,
                message=msg,
                level="warning" if is_overdue else "info",
            )
            task.reminded_at = now
            count += 1
    if count:
        await db.commit()
    return count
