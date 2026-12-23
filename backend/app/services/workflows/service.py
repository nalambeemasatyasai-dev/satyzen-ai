"""Shared workflow query, schedule formatting, and update service used by routes & MCP tools."""
import uuid
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import User
from app.models.workflow import Workflow, WorkflowSchedule, WorkflowStep
from app.schemas.workflow import WorkflowScheduleSchema, WorkflowUpdateRequest
from app.services.workflows.planner import (
    CONFIRMATION_REQUIRED_TOOLS,
    _infer_cron_from_text,
    _normalize_local_cron,
    validate_cron_expression,
)


async def list_user_workflows(db: AsyncSession, user_id: uuid.UUID) -> list[Workflow]:
    """Return all workflows owned by a user, eagerly loading steps and schedules."""
    q = await db.execute(
        select(Workflow)
        .options(selectinload(Workflow.steps), selectinload(Workflow.schedule))
        .where(Workflow.user_id == user_id)
        .order_by(Workflow.created_at.desc())
    )
    return list(q.scalars().all())


async def load_user_workflow(
    db: AsyncSession,
    workflow_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Optional[Workflow]:
    """Load a single workflow owned by user_id, or None if missing/unauthorized."""
    q = await db.execute(
        select(Workflow)
        .options(selectinload(Workflow.steps), selectinload(Workflow.schedule))
        .where(Workflow.id == workflow_id, Workflow.user_id == user_id)
    )
    return q.scalar_one_or_none()


def format_human_schedule(cron_expr: str) -> str:
    """Convert common 5-field cron expressions into friendly plain-English labels."""
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        return f"Custom schedule ({cron_expr})"

    min_p, hour_p, dom_p, mon_p, dow_p = parts
    if hour_p == "*" and dom_p == "*" and mon_p == "*" and dow_p == "*":
        if min_p == "*":
            return "Every 1 minute"
        if min_p.startswith("*/") and min_p[2:].isdigit():
            n = int(min_p[2:])
            return "Every 1 minute" if n == 1 else f"Every {n} minutes"
        if min_p == "0":
            return "Every 1 hour"

    if min_p.isdigit() and hour_p.isdigit():
        m, h = int(min_p), int(hour_p)
        if 0 <= m <= 59 and 0 <= h <= 23:
            period = "PM" if h >= 12 else "AM"
            h12 = 12 if h % 12 == 0 else h % 12
            time_str = f"{h12}:{m:02d} {period}"
            if dom_p == "*" and mon_p == "*" and dow_p == "*":
                return f"Every day at {time_str}"
            if dom_p == "*" and mon_p == "*" and dow_p.lower() in ("mon-fri", "1-5"):
                return f"Weekdays (Mon–Fri) at {time_str}"

    return f"Schedule ({cron_expr})"


def resolve_schedule_from_inputs(
    timezone_name: str,
    enabled: bool,
    schedule_instruction: Optional[str] = None,
    cron_expression: Optional[str] = None,
    human_readable: Optional[str] = None,
) -> WorkflowScheduleSchema:
    """Resolve and validate a schedule update from natural language and/or cron."""
    tz = (timezone_name or "UTC").strip() or "UTC"
    instr = (schedule_instruction or "").strip()
    raw_cron = (cron_expression or "").strip()

    if raw_cron:
        if not validate_cron_expression(raw_cron, tz):
            if instr:
                raw_cron = _infer_cron_from_text(instr)
            else:
                raise ValueError(f"Invalid 5-field cron expression: '{raw_cron}'.")
        elif instr:
            raw_cron = _normalize_local_cron(raw_cron, instr, human_readable or "", tz)
    elif instr:
        raw_cron = _infer_cron_from_text(instr)
    else:
        raise ValueError("Provide schedule_instruction or cron_expression to update the schedule.")

    if not validate_cron_expression(raw_cron, tz):
        raise ValueError(f"Invalid schedule expression '{raw_cron}' for timezone '{tz}'.")

    label = (human_readable or "").strip() or format_human_schedule(raw_cron)
    return WorkflowScheduleSchema(
        cron_expression=raw_cron,
        human_readable=label,
        timezone=tz,
        enabled=enabled,
    )


async def apply_workflow_update(
    db: AsyncSession,
    wf: Workflow,
    payload: WorkflowUpdateRequest,
    user: Optional[User] = None,
) -> Workflow:
    """Apply validated partial updates to an existing workflow and sync APScheduler."""
    if payload.name is not None:
        wf.name = payload.name.strip()
    if payload.description is not None:
        wf.description = payload.description.strip()
    if payload.trigger_type is not None:
        wf.trigger_type = payload.trigger_type
    if payload.status is not None:
        wf.status = payload.status

    if payload.steps is not None:
        await db.execute(delete(WorkflowStep).where(WorkflowStep.workflow_id == wf.id))
        await db.flush()
        for idx, step in enumerate(payload.steps, start=1):
            db.add(
                WorkflowStep(
                    workflow_id=wf.id,
                    step_order=step.step_order or idx,
                    name=step.name,
                    tool_name=step.tool_name,
                    parameters_json=step.parameters_json,
                    requires_confirmation=step.requires_confirmation
                    or (step.tool_name in CONFIRMATION_REQUIRED_TOOLS),
                    description=step.description,
                )
            )

    sched_obj = wf.schedule
    if payload.schedule is not None:
        if not validate_cron_expression(payload.schedule.cron_expression, payload.schedule.timezone):
            raise ValueError("Invalid 5-field cron expression.")
        if sched_obj is None:
            sched_obj = WorkflowSchedule(
                workflow_id=wf.id,
                cron_expression=payload.schedule.cron_expression.strip(),
                human_readable=payload.schedule.human_readable.strip(),
                timezone=payload.schedule.timezone or (user.timezone if user else "UTC"),
                enabled=payload.schedule.enabled and wf.status == "active",
            )
            db.add(sched_obj)
            await db.flush()
        else:
            sched_obj.cron_expression = payload.schedule.cron_expression.strip()
            sched_obj.human_readable = payload.schedule.human_readable.strip()
            sched_obj.timezone = payload.schedule.timezone
            sched_obj.enabled = payload.schedule.enabled

    from app.services.scheduler.service import scheduler_manager

    if sched_obj:
        if wf.trigger_type != "scheduled" or wf.status in ("paused", "draft", "archived"):
            sched_obj.enabled = False
        elif payload.status == "active":
            sched_obj.enabled = True
        await scheduler_manager.register_workflow_schedule(wf, sched_obj, db)
    else:
        scheduler_manager.remove_workflow_schedule(wf.id)

    await db.commit()
    reloaded = await load_user_workflow(db, wf.id, wf.user_id)
    return reloaded or wf
