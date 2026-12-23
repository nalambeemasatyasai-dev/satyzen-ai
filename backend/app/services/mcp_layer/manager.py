"""MCP Client Manager: handles tool discovery, schema sanitization, validation, permissions, and execution."""
import copy
import json
import logging
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import jsonschema
from mcp import Client, StdioServerParameters
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.mcp_layer.server import (
    active_db_session_var,
    approved_execution_var,
    create_workspace_mcp_server,
)

logger = logging.getLogger(__name__)

# Policy matrix defining permission scope & confirmation rules per MCP tool
TOOL_POLICY: dict[str, dict[str, Any]] = {
    "gmail_list_important": {"scope": "gmail:read", "requires_confirmation": False},
    "gmail_search_emails": {"scope": "gmail:read", "requires_confirmation": False},
    "gmail_read_email": {"scope": "gmail:read", "requires_confirmation": False},
    "gmail_create_draft": {"scope": "gmail:draft", "requires_confirmation": False},
    "gmail_send_email": {"scope": "gmail:send", "requires_confirmation": True},
    "calendar_get_upcoming": {"scope": "calendar:read", "requires_confirmation": False},
    "calendar_get_daily_schedule": {"scope": "calendar:read", "requires_confirmation": False},
    "calendar_check_conflicts": {"scope": "calendar:read", "requires_confirmation": False},
    "calendar_list_calendars": {"scope": "calendar:read", "requires_confirmation": False},
    "calendar_create_event": {"scope": "calendar:write", "requires_confirmation": True},
    "task_create": {"scope": "tasks:write", "requires_confirmation": False},
    "task_list": {"scope": "tasks:read", "requires_confirmation": False},
    "task_update": {"scope": "tasks:write", "requires_confirmation": False},
    "workflow_list": {"scope": "workflows:read", "requires_confirmation": False},
    "workflow_update": {"scope": "workflows:write", "requires_confirmation": False},
    "ai_summarize": {"scope": "ai:invoke", "requires_confirmation": False},
    "notify_user": {"scope": "notifications:send", "requires_confirmation": False},
    "util_current_time": {"scope": "utility:read", "requires_confirmation": False},
    "util_next_cron_run": {"scope": "utility:read", "requires_confirmation": False},
}


class ToolPermissionError(PermissionError):
    """Raised when a tool invocation requires explicit user approval first."""


class ToolValidationError(ValueError):
    """Raised when tool arguments fail JSON Schema validation."""


@dataclass
class DiscoveredTool:
    name: str
    server_name: str
    description: str
    input_schema: dict[str, Any]
    permission_scope: str
    requires_confirmation: bool
    transport: str


def _strip_user_id_from_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Remove internal `user_id` from LLM/UI schemas so callers can never spoof another user."""
    clean = copy.deepcopy(schema or {"type": "object", "properties": {}})
    props = clean.get("properties")
    if isinstance(props, dict) and "user_id" in props:
        del props["user_id"]
    req = clean.get("required")
    if isinstance(req, list) and "user_id" in req:
        clean["required"] = [r for r in req if r != "user_id"]
    return clean


class MCPManager:
    """Connects to Satyzen Workspace MCP Server (in-process) and Utility MCP Server (stdio)."""

    def __init__(self) -> None:
        self.workspace_server = create_workspace_mcp_server()
        self._utility_module = "app.services.mcp_layer.utility_stdio_server"
        self._backend_dir = str(Path(__file__).resolve().parents[3])
        self._cached_tools: dict[str, DiscoveredTool] = {}

    async def discover_tools(self, include_stdio: bool = True) -> list[DiscoveredTool]:
        """Query MCP servers via official `mcp.Client` to discover tools and schemas."""
        discovered: list[DiscoveredTool] = []

        # 1. Workspace MCP Server (official mcp.Client in-memory transport)
        async with Client(self.workspace_server) as client:
            res = await client.list_tools()
            for tool in res.tools:
                policy = TOOL_POLICY.get(
                    tool.name, {"scope": "workspace:tool", "requires_confirmation": True}
                )
                dt = DiscoveredTool(
                    name=tool.name,
                    server_name="satyzen-workspace",
                    description=tool.description or "",
                    input_schema=_strip_user_id_from_schema(tool.input_schema),
                    permission_scope=policy["scope"],
                    requires_confirmation=policy["requires_confirmation"],
                    transport="mcp-inprocess",
                )
                discovered.append(dt)

        # 2. Utility MCP Server over genuine JSON-RPC stdio subprocess
        if include_stdio:
            try:
                params = StdioServerParameters(
                    command=sys.executable,
                    args=["-m", self._utility_module],
                    cwd=self._backend_dir,
                )
                async with Client(params, read_timeout_seconds=10.0) as stdio_client:
                    res = await stdio_client.list_tools()
                    for tool in res.tools:
                        policy = TOOL_POLICY.get(
                            tool.name, {"scope": "utility:read", "requires_confirmation": False}
                        )
                        discovered.append(
                            DiscoveredTool(
                                name=tool.name,
                                server_name="satyzen-utilities",
                                description=tool.description or "",
                                input_schema=_strip_user_id_from_schema(tool.input_schema),
                                permission_scope=policy["scope"],
                                requires_confirmation=policy["requires_confirmation"],
                                transport="mcp-stdio",
                            )
                        )
            except Exception as exc:
                logger.warning("Utility stdio MCP server discovery skipped/failed: %s", exc)

        self._cached_tools = {t.name: t for t in discovered}
        return discovered

    async def get_llm_tool_definitions(self, include_stdio: bool = False) -> list[dict[str, Any]]:
        """Format discovered MCP tools as OpenAI/Groq function-calling tool schemas."""
        tools = await self.discover_tools(include_stdio=include_stdio)
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]

    async def invoke_tool(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        tool_name: str,
        arguments: Optional[dict[str, Any]] = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Validate schema & permissions on the backend, inject `user_id`, and invoke via MCP Client."""
        if not self._cached_tools or tool_name not in self._cached_tools:
            await self.discover_tools(include_stdio=True)

        tool_meta = self._cached_tools.get(tool_name)
        if not tool_meta:
            raise ToolValidationError(f"Unknown MCP tool: '{tool_name}'.")

        safe_args = dict(arguments or {})
        safe_args.pop("user_id", None)  # Prevent privilege escalation via spoofed user_id

        # 1. Backend JSON Schema input validation
        try:
            jsonschema.validate(instance=safe_args, schema=tool_meta.input_schema)
        except jsonschema.ValidationError as exc:
            raise ToolValidationError(f"Invalid arguments for '{tool_name}': {exc.message}") from exc

        # 2. Backend permission check (sensitive tools require explicit human confirmation)
        if tool_meta.requires_confirmation and not confirmed:
            raise ToolPermissionError(
                f"Action '{tool_name}' requires explicit user approval before execution."
            )

        # 3. Execute over appropriate MCP Client transport
        if tool_meta.transport == "mcp-stdio":
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", self._utility_module],
                cwd=self._backend_dir,
            )
            async with Client(params, read_timeout_seconds=15.0) as client:
                call_res = await client.call_tool(tool_name, safe_args)
                return self._parse_call_result(tool_name, call_res)

        # Workspace server injects authenticated user_id server-side
        safe_args["user_id"] = str(user_id)
        db_tok = active_db_session_var.set(db)
        appr_tok = approved_execution_var.set(confirmed)
        try:
            async with Client(self.workspace_server) as client:
                call_res = await client.call_tool(tool_name, safe_args)
                return self._parse_call_result(tool_name, call_res)
        except BaseExceptionGroup as eg:
            leaf = _unwrap_exception_group(eg)
            raise RuntimeError(str(leaf)) from eg
        finally:
            active_db_session_var.reset(db_tok)
            approved_execution_var.reset(appr_tok)

    def _parse_call_result(self, tool_name: str, call_res: Any) -> dict[str, Any]:
        texts: list[str] = []
        for block in getattr(call_res, "content", []) or []:
            text_val = getattr(block, "text", None)
            if text_val:
                texts.append(text_val)
        raw_text = "\n".join(texts).strip()
        if getattr(call_res, "is_error", False):
            raise RuntimeError(raw_text or f"MCP tool '{tool_name}' returned an error.")
        try:
            parsed = json.loads(raw_text) if raw_text else {}
            return parsed if isinstance(parsed, dict) else {"result": parsed}
        except json.JSONDecodeError:
            return {"output": raw_text}


def _unwrap_exception_group(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


# Shared singleton instance
mcp_manager = MCPManager()
