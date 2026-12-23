"""LangGraph stateful workflow execution graph."""
import asyncio
import json
import logging
import uuid
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.mcp_layer.manager import (
    ToolPermissionError,
    ToolValidationError,
    mcp_manager,
)

logger = logging.getLogger(__name__)

MAX_READ_RETRIES = 2

FIREWALL_BLOCKED_WRITE_TOOLS = {
    "gmail_send_email",
    "gmail_create_draft",
    "calendar_create_event",
    "task_create",
    "task_update",
    "workflow_update",
}


class WorkflowExecutionState(TypedDict):
    user_id: str
    workflow_id: str
    execution_id: str
    workflow_name: str
    instruction: str
    timezone_name: str
    steps: list[dict[str, Any]]
    current_index: int
    step_results: list[dict[str, Any]]
    gathered_context: dict[str, Any]
    summary_output: str
    status: str  # running | waiting_approval | completed | failed
    pending_approval_step: Optional[dict[str, Any]]
    error_message: Optional[str]
    retry_count: int
    approved_step_orders: list[int]
    firewall_locked: bool
    firewall_findings: list[dict[str, Any]]


def build_workflow_graph(db: AsyncSession):
    """Build a compiled LangGraph StateGraph bound to an active AsyncSession."""

    async def execute_next_step(state: WorkflowExecutionState) -> dict[str, Any]:
        idx = state["current_index"]
        steps = state["steps"]
        if idx >= len(steps):
            return {"status": "completed"}

        step = steps[idx]
        step_order = int(step["step_order"])
        tool_name = step["tool_name"]
        step_name = step["name"]
        params = dict(step.get("parameters_json") or {})
        requires_conf = bool(step.get("requires_confirmation", False))
        approved_orders = set(state.get("approved_step_orders") or [])

        # Email Firewall write-lock: block external/state mutations if prior email triggered prompt injection
        if state.get("firewall_locked") and tool_name in FIREWALL_BLOCKED_WRITE_TOOLS:
            reason = (
                "Blocked by Email Firewall: untrusted email contained suspected prompt-injection "
                "instructions; external write/mutation step aborted."
            )
            return {
                "status": "failed",
                "error_message": f"Step {step_order} ({step_name}) {reason}",
                "step_results": state["step_results"]
                + [
                    {
                        "step_order": step_order,
                        "name": step_name,
                        "tool_name": tool_name,
                        "status": "blocked_by_firewall",
                        "error": reason,
                    }
                ],
            }

        # Human-in-the-loop safety gate: pause and request confirmation before write/send actions
        is_confirmed = step_order in approved_orders
        if requires_conf and not is_confirmed:
            return {
                "status": "waiting_approval",
                "pending_approval_step": step,
                "step_results": state["step_results"]
                + [
                    {
                        "step_order": step_order,
                        "name": step_name,
                        "tool_name": tool_name,
                        "status": "waiting_approval",
                        "message": "Paused for explicit user approval before executing external action.",
                    }
                ],
            }

        # Enrich context-dependent tools with outputs accumulated from previous steps
        if tool_name == "ai_summarize":
            params.setdefault("instruction", state["instruction"])
            if not params.get("context_data"):
                params["context_data"] = json.dumps(state["gathered_context"], default=str)
        elif tool_name == "notify_user":
            params.setdefault("title", state["workflow_name"])
            if not params.get("message"):
                params["message"] = (
                    state["summary_output"]
                    or f"Workflow '{state['workflow_name']}' completed. Context: "
                    + json.dumps(state["gathered_context"], default=str)[:1500]
                )
        elif tool_name == "calendar_get_daily_schedule":
            params.setdefault("timezone_name", state.get("timezone_name", "UTC"))

        # Retry safely for read/AI/notification steps; never blindly retry unconfirmed write mutations
        max_attempts = 1 if requires_conf else (1 + MAX_READ_RETRIES)
        retries_used = state["retry_count"]
        last_error: Optional[Exception] = None
        output: Optional[dict[str, Any]] = None

        for attempt in range(max_attempts):
            try:
                output = await mcp_manager.invoke_tool(
                    db=db,
                    user_id=uuid.UUID(state["user_id"]),
                    tool_name=tool_name,
                    arguments=params,
                    confirmed=is_confirmed,
                )
                last_error = None
                break
            except (ToolPermissionError, ToolValidationError) as exc:
                last_error = exc
                break
            except Exception as exc:
                last_error = exc
                if attempt < max_attempts - 1:
                    retries_used += 1
                    await asyncio.sleep(0.5 * (2**attempt))

        if last_error is not None:
            err_text = str(last_error)
            logger.warning(
                "Workflow %s step %s (%s) failed: %s",
                state["workflow_id"],
                step_order,
                tool_name,
                err_text,
            )
            return {
                "status": "failed",
                "error_message": f"Step {step_order} ({step_name}) failed: {err_text}",
                "retry_count": retries_used,
                "step_results": state["step_results"]
                + [
                    {
                        "step_order": step_order,
                        "name": step_name,
                        "tool_name": tool_name,
                        "status": "failed",
                        "error": err_text,
                    }
                ],
            }

        new_context = dict(state["gathered_context"])
        new_context[f"step_{step_order}_{tool_name}"] = output
        new_summary = state["summary_output"]
        if tool_name == "ai_summarize" and isinstance(output, dict) and output.get("summary"):
            new_summary = str(output["summary"])

        fw_locked = bool(state.get("firewall_locked", False))
        fw_findings = list(state.get("firewall_findings") or [])
        if isinstance(output, dict):
            fw_sum = output.get("firewall_summary")
            if isinstance(fw_sum, dict) and fw_sum.get("flagged"):
                if fw_sum.get("write_lock_recommended"):
                    fw_locked = True
                fw_findings.extend(fw_sum.get("flagged_emails") or [])

        next_idx = idx + 1
        next_status = "completed" if next_idx >= len(steps) else "running"

        return {
            "current_index": next_idx,
            "gathered_context": new_context,
            "summary_output": new_summary,
            "status": next_status,
            "retry_count": retries_used,
            "firewall_locked": fw_locked,
            "firewall_findings": fw_findings,
            "step_results": state["step_results"]
            + [
                {
                    "step_order": step_order,
                    "name": step_name,
                    "tool_name": tool_name,
                    "status": "completed",
                    "output_preview": _compact_preview(output),
                }
            ],
        }

    def route_after_step(state: WorkflowExecutionState) -> str:
        if state["status"] in ("failed", "waiting_approval", "completed"):
            return END
        if state["current_index"] >= len(state["steps"]):
            return END
        return "execute_next_step"

    builder = StateGraph(WorkflowExecutionState)
    builder.add_node("execute_next_step", execute_next_step)
    builder.add_edge(START, "execute_next_step")
    builder.add_conditional_edges("execute_next_step", route_after_step)
    return builder.compile()


def _compact_preview(output: Any) -> Any:
    if isinstance(output, dict):
        text = json.dumps(output, default=str)
        if len(text) <= 800:
            return output
        return {"preview": text[:800] + "..."}
    return str(output)[:800]
