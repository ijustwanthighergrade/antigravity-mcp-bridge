"""Unit tests for argv building, JSON parsing, git diff detection, long prompts, and timeouts (AC-1)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from agy_mcp.audit import AuditLogger
from agy_mcp.config import ServerConfig
from agy_mcp.runner import (
    AgyRequest,
    ProgressUpdate,
    TEMP_PROMPT_DIR_NAME,
    build_agy_argv,
    diff_git_snapshots,
    execute_agy,
    git_status_snapshot,
    normalize_json_schema,
    parse_agy_json_output,
    parse_stream_event,
)


def test_build_agy_argv_includes_all_flags_without_shell(tmp_path: Path) -> None:
    extra = tmp_path / "extra"
    extra.mkdir()
    fake_bin = str(tmp_path / "agy")
    cfg = ServerConfig.from_env({"AGY_BIN": fake_bin})
    req = AgyRequest(
        prompt='Fix "quotes" & $(whoami)',
        cwd=tmp_path,
        mode="auto",
        model="pro",
        effort="high",
        sandbox=True,
        conversation_id="conv-123",
        add_dirs=(extra,),
        json_schema=normalize_json_schema({"type": "object"}),
        timeout_sec=180,
    )
    argv = build_agy_argv(cfg, req, req.prompt)
    assert argv[0] == fake_bin
    assert "-p" in argv
    assert argv[argv.index("-p") + 1] == 'Fix "quotes" & $(whoami)'
    assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--mode" in argv and argv[argv.index("--mode") + 1] == "auto"
    assert "--sandbox" in argv
    assert "--conversation" in argv and argv[argv.index("--conversation") + 1] == "conv-123"
    assert "--model" in argv and argv[argv.index("--model") + 1] == "pro"
    assert "--effort" in argv and argv[argv.index("--effort") + 1] == "high"
    assert "--json-schema" in argv and argv[argv.index("--json-schema") + 1] == '{"type": "object"}'
    assert "--print-timeout" in argv and argv[argv.index("--print-timeout") + 1] == "180s"
    assert "--add-dir" in argv and argv[argv.index("--add-dir") + 1] == str(extra)

    readonly_req = AgyRequest(prompt="review", cwd=tmp_path, mode="readonly", sandbox=True)
    readonly_argv = build_agy_argv(cfg, readonly_req, readonly_req.prompt)
    assert "--mode" not in readonly_argv
    assert "--sandbox" in readonly_argv


def test_parse_agy_json_output_tolerates_leading_and_trailing_logs() -> None:
    clean = '{"conversation_id": "c1", "status": "SUCCESS", "response": "ok"}'
    assert parse_agy_json_output(clean) == {
        "conversation_id": "c1",
        "status": "SUCCESS",
        "response": "ok",
    }

    noisy = (
        "I1225 starting server {not json}\n"
        '{"partial": true}\n'
        "some info line\n"
        '{"conversation_id": "c2", "status": "SUCCESS", "response": "done", "num_turns": 2}\n'
        "trailing log\n"
    )
    parsed = parse_agy_json_output(noisy)
    assert parsed is not None
    assert parsed["conversation_id"] == "c2"
    assert parsed["num_turns"] == 2

    assert parse_agy_json_output("no json at all") is None


@pytest.mark.asyncio
async def test_git_status_snapshot_detects_new_and_remodified_dirty_files(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)

    existing = tmp_path / "existing.txt"
    existing.write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "existing.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    # Make existing.txt dirty before run
    existing.write_text("v2\n", encoding="utf-8")
    before = await git_status_snapshot(tmp_path)
    assert before is not None

    # Modify existing.txt further AND add a new file
    existing.write_text("v3 with extra bytes\n", encoding="utf-8")
    (tmp_path / "added.py").write_text("print(1)\n", encoding="utf-8")
    after = await git_status_snapshot(tmp_path)
    changed = diff_git_snapshots(before, after)

    assert any("added.py" in entry for entry in changed)
    assert any("existing.txt" in entry for entry in changed)


def _create_fake_agy_script(tmp_path: Path, body: str) -> str:
    """Create a tiny cross-platform wrapper executable that mimics agy."""
    py_script = tmp_path / "fake_agy.py"
    py_script.write_text(body, encoding="utf-8")
    if os.name == "nt":
        cmd_wrapper = tmp_path / "fake_agy.cmd"
        cmd_wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{py_script}" %*\r\n', encoding="utf-8")
        return str(cmd_wrapper)
    sh_wrapper = tmp_path / "fake_agy.sh"
    sh_wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py_script}" "$@"\n', encoding="utf-8")
    sh_wrapper.chmod(sh_wrapper.stat().st_mode | stat.S_IEXEC)
    return str(sh_wrapper)


@pytest.mark.asyncio
async def test_execute_agy_long_prompt_uses_temp_file_and_cleans_up(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    fake_agy = _create_fake_agy_script(
        tmp_path,
        """
import json, pathlib, re, sys
args = sys.argv[1:]
p_idx = args.index("-p") + 1
prompt_arg = args[p_idx]
m = re.search(r"`.agy-mcp-tmp/([^`]+)`", prompt_arg)
assert m, f"Expected temp file reference in prompt_arg: {prompt_arg}"
content = (pathlib.Path(".agy-mcp-tmp") / m.group(1)).read_text(encoding="utf-8")
print(json.dumps({
    "conversation_id": "conv-long",
    "status": "SUCCESS",
    "response": f"read {len(content)} chars",
    "num_turns": 1,
}))
""",
    )
    cfg = ServerConfig.from_env(
        {
            "AGY_BIN": fake_agy,
            "AGY_LONG_PROMPT_THRESHOLD": "1000",
            "AGY_LOG_DIR": "off",
        }
    )
    long_prompt = "A" * 2500
    res = await execute_agy(cfg, AgyRequest(prompt=long_prompt, cwd=work, mode="plan"))
    assert res["ok"] is True
    assert res["conversation_id"] == "conv-long"
    assert res["response"] == "read 2500 chars"
    assert not (work / TEMP_PROMPT_DIR_NAME).exists()


@pytest.mark.asyncio
async def test_execute_agy_handles_error_and_audit_log(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    log_dir = tmp_path / "logs"
    fake_agy = _create_fake_agy_script(
        tmp_path,
        """
import sys
print("fatal failure from fake agy", file=sys.stderr)
sys.exit(2)
""",
    )
    cfg = ServerConfig.from_env({"AGY_BIN": fake_agy, "AGY_LOG_DIR": str(log_dir)})
    res = await execute_agy(cfg, AgyRequest(prompt="test", cwd=work, mode="auto"))
    assert res["ok"] is False
    assert "exit_code=2" in (res["error"] or "")
    assert "fatal failure" in (res["error"] or "")

    audit = AuditLogger(log_dir)
    audit.record(
        tool="agy_run",
        cwd=str(work),
        prompt="test",
        mode="auto",
        model=None,
        effort=None,
        sandbox=True,
        result=res,
    )
    lines = (log_dir / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["tool"] == "agy_run"
    assert entry["ok"] is False


@pytest.mark.asyncio
async def test_execute_agy_timeout_terminates_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = tmp_path / "work"
    work.mkdir()
    fake_agy = _create_fake_agy_script(
        tmp_path,
        """
import time
time.sleep(60)
""",
    )
    cfg = ServerConfig.from_env({"AGY_BIN": fake_agy, "AGY_LOG_DIR": "off"})
    # Reduce grace period for fast unit test
    import agy_mcp.runner as runner_mod

    orig_wait_for = runner_mod.asyncio.wait_for

    async def fast_wait_for(aw, timeout=None):
        if timeout and timeout >= 16:
            return await orig_wait_for(aw, timeout=1.0)
        return await orig_wait_for(aw, timeout=timeout)

    monkeypatch.setattr(runner_mod.asyncio, "wait_for", fast_wait_for)
    res = await execute_agy(cfg, AgyRequest(prompt="slow", cwd=work, mode="plan", timeout_sec=1))
    assert res["ok"] is False
    assert res["status"] == "TIMEOUT"
    assert "timed out" in (res["error"] or "")


@pytest.mark.asyncio
async def test_execute_agy_streams_progress_events_and_parses_result(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    fake_agy = _create_fake_agy_script(
        tmp_path,
        """
import json, sys
events = [
    {"event": "init", "conversation_id": "conv-stream-1", "init": {"cwd": "."}},
    {"event": "step_update", "step_update": {"conversation_id": "conv-stream-1", "step_index": 1, "state": "ACTIVE", "step_type": "tool", "tool_name": "run_command", "tool_info": {"name": "run_command", "parameters": {"CommandLine": "pytest -v"}}}},
    {"event": "step_update", "step_update": {"conversation_id": "conv-stream-1", "step_index": 1, "state": "DONE", "step_type": "tool", "tool_name": "run_command", "duration_seconds": 1.2}},
    {"event": "step_update", "step_update": {"conversation_id": "conv-stream-1", "step_index": 2, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "Hello "}},
    {"event": "step_update", "step_update": {"conversation_id": "conv-stream-1", "step_index": 2, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "world"}},
    {"event": "step_update", "step_update": {"conversation_id": "conv-stream-1", "step_index": 2, "state": "DONE", "step_type": "agent_response", "duration_seconds": 0.4}},
    {"event": "result", "result": {"conversation_id": "conv-stream-1", "status": "SUCCESS", "response": "Hello world", "duration_seconds": 1.6, "num_turns": 1, "usage": {"total_tokens": 42}}},
]
for ev in events:
    print(json.dumps(ev), flush=True)
""",
    )
    cfg = ServerConfig.from_env({"AGY_BIN": fake_agy, "AGY_LOG_DIR": "off"})
    updates: list[ProgressUpdate] = []

    async def on_progress(update: ProgressUpdate) -> None:
        updates.append(update)

    res = await execute_agy(cfg, AgyRequest(prompt="test stream", cwd=work, mode="readonly"), on_progress=on_progress)
    assert res["ok"] is True
    assert res["conversation_id"] == "conv-stream-1"
    assert res["response"] == "Hello world"
    assert res["usage"] == {"total_tokens": 42}
    # Verify init, tool start, tool done, single drafting start (not per-delta!), and model turn done
    messages = [u.message for u in updates]
    assert len(messages) == 5
    assert "Initialized Antigravity session" in messages[0]
    assert "running run_command (pytest -v)" in messages[1]
    assert "completed run_command (1.2s)" in messages[2]
    assert "drafting response" in messages[3]
    assert "model turn completed" in messages[4]


def test_parse_stream_event_handles_non_json_lines() -> None:
    seen: set[int] = set()
    assert parse_stream_event("plain log line", seen) == (None, None, None)
    assert parse_stream_event("{malformed", seen) == (None, None, None)


