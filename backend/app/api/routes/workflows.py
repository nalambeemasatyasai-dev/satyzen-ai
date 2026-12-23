"""Workflow planning, creation, scheduling, pausing, and manual execution routes."""
import uuid
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.execution import ExecutionRecord
from app.models.user import User
from app.models.workflow import Workflow, WorkflowSchedule, WorkflowStep
from app.schemas.workflow import (
    ExecutionRecordResponse,
    WorkflowDraftPayload,
    WorkflowPlanRequest,
    WorkflowResponse,
    WorkflowUpdateRequest,
)
from app.services.llm.base import LLMConfigurationError
from app.services.llm.registry import resolve_valid_model
from app.services.mcp_layer.manager import mcp_manager
from app.services.scheduler.service import scheduler_manager
from app.services.workflows.engine import execute_workflow
from app.services.workflows.planner import (
    CONFIRMATION_REQUIRED_TOOLS,
    plan_workflow_from_instruction,
    validate_cron_expression,
)
from app.services.workflows.service import (
    apply_workflow_update,
    list_user_workflows,
    load_user_workflow,
)

router = APIRouter(prefix="/workflows", tags=["Workflows"])


async def _load_workflow(db: AsyncSession, workflow_id: uuid.UUID, user_id: uuid.UUID) -> Workflow:
    wf = await load_user_workflow(db, workflow_id, user_id)
    if not wf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found.")
    return wf


@router.post("/plan", response_model=WorkflowDraftPayload)
async def plan_workflow(
    payload: WorkflowPlanRequest,
    current_user: Annotated[User, Depends(get_current_user)],
) -> WorkflowDraftPayload:
    """Convert natural language into a structured workflow draft for review before saving/activating."""
    tools = await mcp_manager.discover_tools(include_stdio=False)
    catalog = [
        {"name": t.name, "description": t.description, "input_schema": t.input_schema}
        for t in tools
    ]
    try:
        draft = await plan_workflow_from_instruction(
            instruction=payload.instruction,
            available_tools=catalog,
            timezone_name=payload.timezone or current_user.timezone or "UTC",
            model=await resolve_valid_model(current_user.preferred_model),
        )
        draft.conversation_id = payload.conversation_id
        return draft
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not plan workflow from instruction: {exc}",
        ) from exc


@router.get("", response_model=list[WorkflowResponse])
async def list_workflows(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[WorkflowResponse]:
    workflows = await list_user_workflows(db, current_user.id)
    return [WorkflowResponse.model_validate(wf) for wf in workflows]


@router.post("", response_model=WorkflowResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    payload: WorkflowDraftPayload,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WorkflowResponse:
    """Persist a reviewed workflow draft to PostgreSQL and optionally activate its schedule."""
    if payload.trigger_type == "scheduled" and not payload.schedule:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scheduled workflows require a valid schedule object.",
        )
    if payload.schedule and not validate_cron_expression(
        payload.schedule.cron_expression, payload.schedule.timezone
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid cron expression: '{payload.schedule.cron_expression}'. Expected 5 fields (e.g. '0 8 * * *').",
        )

    initial_status = "active" if payload.activate_immediately else "draft"
    wf = Workflow(
        user_id=current_user.id,
        conversation_id=payload.conversation_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        original_instruction=payload.original_instruction.strip(),
        trigger_type=payload.trigger_type,
        status=initial_status,
        required_integrations=payload.required_integrations,
        requires_approval_on_actions=True,
    )
    db.add(wf)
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

    if payload.schedule:
        sched_enabled = bool(payload.activate_immediately)
        sched = WorkflowSchedule(
            workflow_id=wf.id,
            cron_expression=payload.schedule.cron_expression.strip(),
            human_readable=payload.schedule.human_readable.strip(),
            timezone=payload.schedule.timezone or current_user.timezone or "UTC",
            enabled=sched_enabled,
        )
        db.add(sched)
        await db.flush()
        await scheduler_manager.register_workflow_schedule(wf, sched, db)

    await db.commit()
    reloaded = await _load_workflow(db, wf.id, current_user.id)
    return WorkflowResponse.model_validate(reloaded)


@router.get("/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WorkflowResponse:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    return WorkflowResponse.model_validate(wf)


@router.patch("/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(
    workflow_id: uuid.UUID,
    payload: WorkflowUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WorkflowResponse:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    try:
        updated = await apply_workflow_update(db, wf, payload, user=current_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return WorkflowResponse.model_validate(updated)


@router.post("/{workflow_id}/activate", response_model=WorkflowResponse)
async def activate_workflow(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WorkflowResponse:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    wf.status = "active"
    if wf.schedule:
        wf.schedule.enabled = True
        await scheduler_manager.register_workflow_schedule(wf, wf.schedule, db)
    await db.commit()
    reloaded = await _load_workflow(db, wf.id, current_user.id)
    return WorkflowResponse.model_validate(reloaded)


@router.post("/{workflow_id}/pause", response_model=WorkflowResponse)
async def pause_workflow(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WorkflowResponse:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    wf.status = "paused"
    if wf.schedule:
        wf.schedule.enabled = False
        wf.schedule.next_run_at = None
    scheduler_manager.remove_workflow_schedule(wf.id)
    await db.commit()
    reloaded = await _load_workflow(db, wf.id, current_user.id)
    return WorkflowResponse.model_validate(reloaded)


@router.post("/{workflow_id}/run", response_model=ExecutionRecordResponse)
async def run_workflow_manually(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    x_idempotency_key: Optional[str] = Header(default=None),
) -> ExecutionRecordResponse:
    """Trigger immediate manual execution of a workflow with idempotency protection."""
    wf = await _load_workflow(db, workflow_id, current_user.id)
    record = await execute_workflow(
        db=db,
        workflow_id=wf.id,
        user_id=current_user.id,
        trigger_source="manual",
        idempotency_key=x_idempotency_key,
    )
    resp = ExecutionRecordResponse.model_validate(record)
    resp.workflow_name = wf.name
    return resp


@router.get("/{workflow_id}/executions", response_model=list[ExecutionRecordResponse])
async def get_workflow_executions(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ExecutionRecordResponse]:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    q = await db.execute(
        select(ExecutionRecord)
        .where(ExecutionRecord.workflow_id == wf.id, ExecutionRecord.user_id == current_user.id)
        .order_by(ExecutionRecord.started_at.desc())
        .limit(50)
    )
    out: list[ExecutionRecordResponse] = []
    for rec in q.scalars().all():
        item = ExecutionRecordResponse.model_validate(rec)
        item.workflow_name = wf.name
        out.append(item)
    return out


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(
    workflow_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    wf = await _load_workflow(db, workflow_id, current_user.id)
    scheduler_manager.remove_workflow_schedule(wf.id)
    await db.delete(wf)
    await db.commit()
