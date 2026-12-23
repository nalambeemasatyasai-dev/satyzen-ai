"""Activity history, human-in-the-loop approvals, and notifications endpoints."""
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.execution import ApprovalRequest, ExecutionRecord, Notification
from app.models.user import User
from app.models.workflow import Workflow
from app.schemas.activity import ApprovalRequestResponse, NotificationResponse
from app.schemas.integration import ApprovalDecisionRequest
from app.schemas.workflow import ExecutionRecordResponse
from app.services.mcp_layer.manager import mcp_manager
from app.services.workflows.engine import execute_workflow

router = APIRouter(prefix="/activity", tags=["Activity"])


@router.get("/executions", response_model=list[ExecutionRecordResponse])
async def list_executions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ExecutionRecordResponse]:
    q = await db.execute(
        select(ExecutionRecord, Workflow.name)
        .join(Workflow, Workflow.id == ExecutionRecord.workflow_id)
        .where(ExecutionRecord.user_id == current_user.id)
        .order_by(ExecutionRecord.started_at.desc())
        .limit(100)
    )
    items: list[ExecutionRecordResponse] = []
    for rec, wf_name in q.all():
        dto = ExecutionRecordResponse.model_validate(rec)
        dto.workflow_name = wf_name
        items.append(dto)
    return items


@router.get("/approvals", response_model=list[ApprovalRequestResponse])
async def list_approvals(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[ApprovalRequestResponse]:
    q = await db.execute(
        select(ApprovalRequest)
        .where(ApprovalRequest.user_id == current_user.id)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(100)
    )
    return [ApprovalRequestResponse.model_validate(a) for a in q.scalars().all()]


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalRequestResponse)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApprovalRequestResponse:
    """Explicitly approve or reject a sensitive action (idempotent: executes at most once)."""
    q = await db.execute(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id, ApprovalRequest.user_id == current_user.id
        )
    )
    approval = q.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    if approval.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval request has already been processed (status={approval.status}).",
        )

    now = datetime.now(timezone.utc)
    approval.reviewed_at = now

    if payload.decision == "reject":
        approval.status = "rejected"
        approval.execution_result = payload.note or "Rejected by user."
        if approval.execution_id:
            exec_rec = await db.get(ExecutionRecord, approval.execution_id)
            if exec_rec and exec_rec.status == "waiting_approval":
                exec_rec.status = "failed"
                exec_rec.error_message = "Action rejected by user."
                exec_rec.completed_at = now
        await db.commit()
        await db.refresh(approval)
        return ApprovalRequestResponse.model_validate(approval)

    # Approved: execute the gated action cleanly (idempotent)
    meta = approval.payload_json or {}
    tool_name = meta.get("tool_name") or approval.action_type
    params = meta.get("parameters_json") or {}

    try:
        if approval.execution_id and approval.workflow_id:
            exec_rec = await db.get(ExecutionRecord, approval.execution_id)
            step_order = int(meta.get("step_order", 1))
            if exec_rec:
                resumed = await execute_workflow(
                    db=db,
                    workflow_id=approval.workflow_id,
                    user_id=current_user.id,
                    trigger_source="approval_resumed",
                    idempotency_key=exec_rec.idempotency_key,
                    approved_step_orders=[step_order],
                    start_index=max(0, step_order - 1),
                    existing_execution=exec_rec,
                )
                approval.status = "executed" if resumed.status != "failed" else "failed"
                approval.execution_result = resumed.summary_output or resumed.error_message or f"Workflow status: {resumed.status}"
        else:
            res = await mcp_manager.invoke_tool(
                db=db,
                user_id=current_user.id,
                tool_name=tool_name,
                arguments=params,
                confirmed=True,
            )
            approval.status = "executed"
            approval.execution_result = str(res)
    except Exception as exc:
        approval.status = "failed"
        approval.execution_result = str(exc)

    await db.commit()
    await db.refresh(approval)
    return ApprovalRequestResponse.model_validate(approval)


@router.get("/notifications", response_model=list[NotificationResponse])
async def list_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[NotificationResponse]:
    q = await db.execute(
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
    )
    return [NotificationResponse.model_validate(n) for n in q.scalars().all()]


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    await db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == current_user.id)
        .values(is_read=True)
    )
    await db.commit()


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_notifications_read(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    await db.execute(
        update(Notification).where(Notification.user_id == current_user.id).values(is_read=True)
    )
    await db.commit()
