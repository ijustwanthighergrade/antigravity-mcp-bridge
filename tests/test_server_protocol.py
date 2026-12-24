"""MCP stdio protocol handshake and tool-surface verification (AC-1)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "src" / "agy_mcp" / "server.py"
EXPECTED_TOOLS = {
    "agy_run",
    "agy_review",
    "agy_resume",
    "agy_start_job",
    "agy_job_status",
    "agy_cancel_job",
    "agy_info",
}


@pytest.mark.asyncio
async def test_mcp_stdio_handshake_lists_all_tools_and_enforces_policy(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        env={
            "AGY_ALLOWED_ROOTS": str(allowed),
            "AGY_ALLOW_UNSANDBOXED": "false",
            "AGY_LOG_DIR": str(tmp_path / "logs"),
        },
    )

    t0 = time.monotonic()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            handshake_elapsed = time.monotonic() - t0
            assert handshake_elapsed < 5.0

            tools_resp = await session.list_tools()
            tool_names = {tool.name for tool in tools_resp.tools}
            assert tool_names == EXPECTED_TOOLS
            for tool in tools_resp.tools:
                props = (tool.input_schema or {}).get("properties", {})
                assert "ctx" not in props, f"Internal MCP Context leaked into schema for {tool.name}"

            # Call agy_info without invoking external agy models
            info_res = await session.call_tool("agy_info", {"include_models": False})
            info_payload = json.loads(info_res.content[0].text)
            assert info_payload["ok"] is True
            assert info_payload["config"]["allow_unsandboxed"] is False

            # Call agy_review outside allowed root -> must fail cleanly with POLICY_ERROR
            denied_res = await session.call_tool(
                "agy_review",
                {"prompt": "inspect", "cwd": str(outside)},
            )
            denied_payload = json.loads(denied_res.content[0].text)
            assert denied_payload["ok"] is False
            assert denied_payload["status"] == "POLICY_ERROR"
            assert "AGY_ALLOWED_ROOTS" in denied_payload["error"]
