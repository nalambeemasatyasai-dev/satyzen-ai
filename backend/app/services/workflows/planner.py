"""Converts natural-language instructions into validated structured workflows via LLM + MCP catalog."""
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger

from app.schemas.workflow import (
    WorkflowDraftPayload,
    WorkflowScheduleSchema,
    WorkflowStepSchema,
)
from app.services.llm.registry import get_all_models, get_llm_provider, get_model_capabilities

logger = logging.getLogger(__name__)

# Tools that mutate external state or send communications ALWAYS require human confirmation
CONFIRMATION_REQUIRED_TOOLS = {
    "gmail_send_email",
    "calendar_create_event",
    "system_destructive_action",
}

TOOL_INTEGRATION_MAP = {
    "gmail_list_important": "gmail",
    "gmail_search_emails": "gmail",
    "gmail_read_email": "gmail",
    "gmail_create_draft": "gmail",
    "gmail_send_email": "gmail",
    "calendar_get_upcoming": "google_calendar",
    "calendar_get_daily_schedule": "google_calendar",
    "calendar_check_conflicts": "google_calendar",
    "calendar_create_event": "google_calendar",
    "task_create": "tasks",
    "task_list": "tasks",
    "task_update": "tasks",
    "ai_summarize": "ai",
    "notify_user": "notifications",
}


def validate_cron_expression(expr: str, timezone_name: str = "UTC") -> bool:
    """Validate standard 5-field cron expressions using APScheduler's CronTrigger."""
    parts = expr.strip().split()
    if len(parts) != 5:
        return False
    try:
        CronTrigger.from_crontab(expr.strip(), timezone=timezone_name)
        return True
    except Exception:
        return False


def _sanitize_draft(raw: dict[str, Any], instruction: str, timezone_name: str) -> WorkflowDraftPayload:
    """Normalize and enforce security invariants on an LLM-generated workflow plan."""
    trigger_type = raw.get("trigger_type", "manual")
    if trigger_type not in ("manual", "scheduled"):
        trigger_type = "scheduled" if raw.get("schedule") else "manual"

    raw_steps = raw.get("steps") or []
    steps: list[WorkflowStepSchema] = []
    integrations: set[str] = set()

    for idx, s in enumerate(raw_steps, start=1):
        tool_name = str(s.get("tool_name") or "ai_summarize").strip()
        if tool_name not in TOOL_INTEGRATION_MAP:
            # Map unknown tool names safely to ai_summarize unless clearly mapped
            tool_name = "ai_summarize"
        integ = TOOL_INTEGRATION_MAP[tool_name]
        if integ in ("gmail", "google_calendar"):
            integrations.add(integ)

        requires_conf = bool(s.get("requires_confirmation", False)) or (
            tool_name in CONFIRMATION_REQUIRED_TOOLS
        )
        steps.append(
            WorkflowStepSchema(
                step_order=idx,
                name=str(s.get("name") or f"Step {idx}")[:150],
                tool_name=tool_name,
                parameters_json=s.get("parameters_json") if isinstance(s.get("parameters_json"), dict) else {},
                requires_confirmation=requires_conf,
                description=str(s.get("description") or ""),
            )
        )

    if not steps:
        steps.append(
            WorkflowStepSchema(
                step_order=1,
                name="Analyze and Summarize Request",
                tool_name="ai_summarize",
                parameters_json={"instruction": instruction},
                requires_confirmation=False,
                description="Use AI to process the workflow instruction.",
            )
        )

    schedule_obj: Optional[WorkflowScheduleSchema] = None
    if trigger_type == "scheduled":
        raw_sched = raw.get("schedule") or {}
        cron_expr = str(raw_sched.get("cron_expression") or "0 8 * * *").strip()
        human = str(raw_sched.get("human_readable") or f"Schedule ({cron_expr})").strip()
        if not validate_cron_expression(cron_expr, timezone_name):
            cron_expr = _infer_cron_from_text(instruction)
        else:
            cron_expr = _normalize_local_cron(cron_expr, instruction, human, timezone_name)
        schedule_obj = WorkflowScheduleSchema(
            cron_expression=cron_expr,
            human_readable=human,
            timezone=timezone_name,
            enabled=False,
        )

    return WorkflowDraftPayload(
        name=str(raw.get("name") or "Automated Assistant Workflow")[:200],
        description=str(raw.get("description") or instruction)[:2000],
        original_instruction=instruction,
        trigger_type=trigger_type,
        required_integrations=sorted(integrations),
        steps=steps,
        schedule=schedule_obj,
        activate_immediately=False,
    )


def _extract_explicit_clock_time(text: str) -> Optional[tuple[int, int]]:
    """Return (hour_24, minute) if text explicitly names a single am/pm or HH:MM clock time."""
    if not text:
        return None
    m_ampm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.IGNORECASE)
    if m_ampm:
        hour = int(m_ampm.group(1))
        minute = int(m_ampm.group(2) or 0)
        ampm = m_ampm.group(3).lower()
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            if ampm == "pm" and hour < 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            return (hour, minute)
    m_24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m_24:
        return (int(m_24.group(1)), int(m_24.group(2)))
    return None


def _normalize_local_cron(
    cron_expr: str,
    instruction: str,
    human_readable: str,
    timezone_name: str,
) -> str:
    """Undo accidental UTC shifts when an LLM converts an explicit local clock time to UTC."""
    parts = cron_expr.strip().split()
    if len(parts) != 5 or not (parts[0].isdigit() and parts[1].isdigit()):
        return cron_expr

    target = _extract_explicit_clock_time(instruction) or _extract_explicit_clock_time(human_readable)
    if not target:
        return cron_expr

    local_hour, local_min = target
    cron_min, cron_hour = int(parts[0]), int(parts[1])
    if (cron_hour, cron_min) == (local_hour, local_min):
        return cron_expr

    try:
        tz = ZoneInfo(timezone_name)
        sample_local = datetime(2026, 1, 15, local_hour, local_min, tzinfo=tz)
        sample_utc = sample_local.astimezone(timezone.utc)
        if (cron_hour, cron_min) == (sample_utc.hour, sample_utc.minute):
            return f"{local_min} {local_hour} {parts[2]} {parts[3]} {parts[4]}"
    except Exception:
        pass
    return cron_expr


def _infer_cron_from_text(text: str) -> str:
    """Best-effort 5-field cron fallback if an LLM outputs a malformed cron expression."""
    low = text.lower()
    m_min = re.search(r"\bevery\s+(\d{1,2})\s*(?:min|mins|minute|minutes)\b", low)
    if m_min:
        step = max(1, min(59, int(m_min.group(1))))
        return "* * * * *" if step == 1 else f"*/{step} * * * *"
    if re.search(r"\bevery\s+(?:min|minute)\b", low):
        return "* * * * *"
    if "every hour" in low or "hourly" in low:
        return "0 * * * *"

    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", low)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        ampm = m.group(3)
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            if "weekday" in low or "monday to friday" in low:
                return f"{minute} {hour} * * mon-fri"
            return f"{minute} {hour} * * *"
    return "0 8 * * *"


async def plan_workflow_from_instruction(
    instruction: str,
    available_tools: list[dict[str, Any]],
    timezone_name: str = "UTC",
    model: Optional[str] = None,
) -> WorkflowDraftPayload:
    """Use the configured LLM provider + discovered MCP tool schemas to plan a structured workflow."""
    provider = get_llm_provider()

    # Ensure workflow planning selects a JSON-capable model if the caller's model lacks json_mode
    chosen_model = model
    caps = await get_model_capabilities(chosen_model)
    if caps and not caps.get("supports_json_mode", True):
        all_models = await get_all_models()
        json_capable = next((m for m in all_models if m.get("supports_json_mode")), None)
        if json_capable:
            chosen_model = json_capable["id"]
    use_json_mode = bool(caps.get("supports_json_mode", True)) if caps else True
    tool_catalog_desc = "\n".join(
        f"- {t['name']}: {t['description']} | schema={json.dumps(t['input_schema'])}"
        for t in available_tools
    )

    system_prompt = (
        "You are Satyzen AI's Workflow Architect. Convert the user's natural-language automation request "
        "into a strict JSON workflow plan using ONLY the available MCP tools listed below.\n\n"
        f"Available MCP tools:\n{tool_catalog_desc}\n\n"
        "Rules:\n"
        "1. Output strictly valid JSON matching this schema:\n"
        "{\n"
        '  "name": "Short workflow title",\n'
        '  "description": "Clear 1-2 sentence summary",\n'
        '  "trigger_type": "scheduled" | "manual",\n'
        '  "schedule": {"cron_expression": "0 8 * * *", "human_readable": "Every day at 8:00 AM"} or null,\n'
        '  "steps": [\n'
        "    {\n"
        '      "step_order": 1,\n'
        '      "name": "Step title",\n'
        '      "tool_name": "exact_tool_name_from_catalog",\n'
        '      "parameters_json": {},\n'
        '      "requires_confirmation": false,\n'
        '      "description": "What this step does"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "2. Set requires_confirmation=true for gmail_send_email or calendar_create_event.\n"
        "3. When summarizing retrieved emails/events, include an ai_summarize step after data-fetch steps.\n"
        "4. When the user asks to be notified, alerted, or sent a summary, include a final notify_user step.\n"
        "5. Write schedule.cron_expression strictly in the User timezone (LOCAL time). NEVER convert hours or minutes to UTC. "
        "For example, even if User timezone is Asia/Kolkata, '8 AM' MUST be '0 8 * * *' and '6:18 PM' MUST be '18 18 * * *' (NOT '48 12 * * *'). "
        "For recurring intervals like 'every 15 minutes', use '*/15 * * * *'; 'every 5 minutes' -> '*/5 * * * *'; 'every hour' -> '0 * * * *'.\n"
    )

    result = await provider.complete(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"User timezone: {timezone_name}\nInstruction: {instruction}"},
        ],
        model=chosen_model,
        temperature=0.1,
        json_mode=use_json_mode,
    )

    parsed = json.loads(result.content)
    return _sanitize_draft(parsed, instruction=instruction, timezone_name=timezone_name)
