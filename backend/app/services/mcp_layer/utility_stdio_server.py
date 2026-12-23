"""Standalone stdio MCP Server demonstrating real JSON-RPC subprocess transport over stdio."""
import json
from datetime import datetime, timezone

from apscheduler.triggers.cron import CronTrigger
from mcp.server import MCPServer

utility_mcp = MCPServer(
    name="satyzen-utilities",
    instructions="Stateless time, schedule validation, and productivity helper tools over MCP stdio.",
)


@utility_mcp.tool(
    name="util_current_time",
    description="Return the current UTC timestamp and ISO-8601 date.",
)
def util_current_time() -> str:
    now = datetime.now(timezone.utc)
    return json.dumps({"utc_iso": now.isoformat(), "date": now.date().isoformat()})


@utility_mcp.tool(
    name="util_next_cron_run",
    description="Validate a 5-field cron expression and compute its next scheduled UTC trigger timestamp.",
)
def util_next_cron_run(cron_expression: str, timezone_name: str = "UTC") -> str:
    trigger = CronTrigger.from_crontab(cron_expression.strip(), timezone=timezone_name)
    next_fire = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
    return json.dumps(
        {
            "valid": True,
            "cron_expression": cron_expression,
            "timezone": timezone_name,
            "next_run_iso": next_fire.isoformat() if next_fire else None,
        }
    )


if __name__ == "__main__":
    utility_mcp.run(transport="stdio")
