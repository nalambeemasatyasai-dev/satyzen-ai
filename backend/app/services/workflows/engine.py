"""Idempotent workflow execution engine with approval pause/resume and failure alerting."""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.execution import ApprovalRequest, ExecutionRecord
from app.models.user import User
from app.models.workflow import Workflow
from app.services.notification_service import dispatch_notification
from app.services.workflows.graph import WorkflowExecutionState, build_workflow_graph

logger = logging.getLogger(__name__)


async def execute_workflow(
    db: AsyncSession,
    workflow_id: uuid.UUID,
    user_id: uuid.UUID,
    trigger_source: str = "manual",
    idempotency_key: Optional[str] = None,
    approved_step_orders: Optional[list[int]] = None,
    start_index: int = 0,
    existing_execution: Optional[ExecutionRecord] = None,
) -> ExecutionRecord:
    """Execute a workflow cleanly with idempotency protection and execution logging."""
    idem_key = idempotency_key or f"{trigger_source}:{workflow_id}:{uuid.uuid4()}"

    # Deduplicate if an execution already exists for this idempotency key (unless explicitly resuming)
    if existing_execution is None:
        dup_q = await db.execute(
            select(ExecutionRecord).where(ExecutionRecord.idempotency_key == idem_key)
        )
        existing_dup = dup_q.scalar_one_or_none()
        if existing_dup:
            logger.info("Skipping duplicate workflow execution for idempotency_key=%s", idem_key)
            return existing_dup

    wf_q = await db.execute(
        select(Workflow)
        .options(selectinload(Workflow.steps), selectinload(Workflow.schedule))
        .where(Workflow.id == workflow_id, Workflow.user_id == user_id)
    )
    workflow = wf_q.scalar_one_or_none()
    if not workflow:
        raise ValueError("Workflow not found.")

    user = await db.get(User, user_id)
    if not user:
        raise ValueError("Workflow owner not found.")

    now = datetime.now(timezone.utc)
    if existing_execution is None:
        record = ExecutionRecord(
            workflow_id=workflow.id,
            user_id=user.id,
            idempotency_key=idem_key,
            trigger_source=trigger_source,
            status="running",
            started_at=now,
            step_results_json=[],
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)
    else:
        record = existing_execution
        record.status = "running"
        await db.commit()

    ordered_steps = sorted(workflow.steps, key=lambda s: s.step_order)
    step_dicts: list[dict[str, Any]] = [
        {
            "step_order": s.step_order,
            "name": s.name,
            "tool_name": s.tool_name,
            "parameters_json": s.parameters_json or {},
            "requires_confirmation": s.requires_confirmation,
            "description": s.description,
        }
        for s in ordered_steps
    ]

    initial_state: WorkflowExecutionState = {
        "user_id": str(user.id),
        "workflow_id": str(workflow.id),
        "execution_id": str(record.id),
        "workflow_name": workflow.name,
        "instruction": workflow.original_instruction,
        "timezone_name": (workflow.schedule.timezone if workflow.schedule else None) or user.timezone or "UTC",
        "steps": step_dicts,
        "current_index": start_index,
        "step_results": list(record.step_results_json or []) if existing_execution else [],
        "gathered_context": {},
        "summary_output": "",
        "status": "running",
        "pending_approval_step": None,
        "error_message": None,
        "retry_count": record.retry_count or 0,
        "approved_step_orders": list(approved_step_orders or []),
        "firewall_locked": False,
        "firewall_findings": [],
    }

    graph = build_workflow_graph(db)
    final_state = await graph.ainvoke(initial_state)

    finished_at = datetime.now(timezone.utc)
    final_status = final_state["status"]
    record.step_results_json = final_state["step_results"]
    record.retry_count = final_state["retry_count"]
    record.summary_output = final_state.get("summary_output") or None
    record.error_message = final_state.get("error_message")
    record.status = final_status

    if final_status in ("completed", "failed"):
        record.completed_at = finished_at

    workflow.last_run_at = finished_at
    workflow.last_status = final_status
    if workflow.schedule:
        workflow.schedule.last_run_at = finished_at

    # Handle paused step awaiting human confirmation
    if final_status == "waiting_approval" and final_state.get("pending_approval_step"):
        pending_step = final_state["pending_approval_step"]
        approval = ApprovalRequest(
            user_id=user.id,
            workflow_id=workflow.id,
            execution_id=record.id,
            action_type=pending_step["tool_name"],
            title=f"Approve '{pending_step['name']}' in {workflow.name}",
            description=(
                f"Workflow '{workflow.name}' paused at step {pending_step['step_order']} "
                f"({pending_step['tool_name']}) and needs your confirmation before executing."
            ),
            payload_json={
                "step_order": pending_step["step_order"],
                "tool_name": pending_step["tool_name"],
                "parameters_json": pending_step.get("parameters_json") or {},
            },
            idempotency_key=f"approval:{record.id}:step:{pending_step['step_order']}",
            status="pending",
        )
        db.add(approval)
        await dispatch_notification(
            db=db,
            user=user,
            title=f"Approval Needed: {workflow.name}",
            message=approval.description,
            level="warning",
            workflow_id=workflow.id,
            execution_id=record.id,
        )
    elif final_status == "failed":
        await dispatch_notification(
            db=db,
            user=user,
            title=f"Workflow Failed: {workflow.name}",
            message=record.error_message or "Workflow execution encountered an error.",
            level="error",
            workflow_id=workflow.id,
            execution_id=record.id,
        )
    elif final_state.get("firewall_findings"):
        count = len(final_state["firewall_findings"])
        await dispatch_notification(
            db=db,
            user=user,
            title=f"Email Firewall Alert: {workflow.name}",
            message=(
                f"Neutralized suspected prompt-injection instructions across {count} email(s) "
                "during this workflow run."
            ),
            level="warning",
            workflow_id=workflow.id,
            execution_id=record.id,
        )

    await db.commit()
    await db.refresh(record)
    return record
