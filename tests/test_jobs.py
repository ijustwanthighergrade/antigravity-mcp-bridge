"""Unit tests for async background JobManager (F5)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from agy_mcp.audit import AuditLogger
from agy_mcp.config import PolicyError, ServerConfig
from agy_mcp.jobs import JobManager
from agy_mcp.runner import AgyRequest, ProgressUpdate


@pytest.mark.asyncio
async def test_job_lifecycle_complete_and_list(tmp_path: Path) -> None:
    cfg = ServerConfig.from_env({"AGY_LOG_DIR": str(tmp_path / "logs"), "AGY_MAX_CONCURRENT_JOBS": "2"})
    audit = AuditLogger(cfg.log_dir)

    async def fake_exec(_cfg: ServerConfig, req: AgyRequest, on_progress=None) -> dict[str, Any]:
        if on_progress:
            on_progress(ProgressUpdate(step=0, message="Initialized session", conversation_id="conv-job-1"))
            on_progress(ProgressUpdate(step=1, message="Step 1: running pytest", conversation_id="conv-job-1"))
        await asyncio.sleep(0.05)
        return {
            "ok": True,
            "conversation_id": "conv-job-1",
            "status": "SUCCESS",
            "response": f"ran: {req.prompt}",
            "changed_files": ["A hello.txt"],
            "duration_seconds": 0.05,
            "num_turns": 1,
            "usage": {"total_tokens": 10},
            "error": None,
        }

    mgr = JobManager(cfg, audit, executor=fake_exec)
    started = mgr.start_job(AgyRequest(prompt="do work", cwd=tmp_path, mode="auto"))
    job_id = started["job_id"]
    assert started["status"] == "running"

    await asyncio.sleep(0.15)
    status = mgr.get_status(job_id)
    assert status["status"] == "completed"
    assert status["conversation_id"] == "conv-job-1"
    assert status["latest_step"] == 1
    assert status["latest_message"] == "Step 1: running pytest"
    assert len(status["recent_events"]) == 2
    assert status["result"]["conversation_id"] == "conv-job-1"

    listing = mgr.get_status()
    assert listing["ok"] is True
    assert listing["total_count"] == 1
    assert listing["running_count"] == 0


@pytest.mark.asyncio
async def test_job_concurrency_limit_and_cancel(tmp_path: Path) -> None:
    cfg = ServerConfig.from_env({"AGY_LOG_DIR": "off", "AGY_MAX_CONCURRENT_JOBS": "1"})
    audit = AuditLogger(None)
    gate = asyncio.Event()

    async def slow_exec(_cfg: ServerConfig, _req: AgyRequest) -> dict[str, Any]:
        await gate.wait()
        return {"ok": True, "status": "SUCCESS", "response": "done"}

    mgr = JobManager(cfg, audit, executor=slow_exec)
    started = mgr.start_job(AgyRequest(prompt="slow", cwd=tmp_path, mode="auto"))
    job_id = started["job_id"]

    with pytest.raises(PolicyError, match="Maximum concurrent background jobs"):
        mgr.start_job(AgyRequest(prompt="second", cwd=tmp_path, mode="auto"))

    cancelled = await mgr.cancel_job(job_id)
    assert cancelled["status"] == "cancelled"
    assert cancelled["result"]["status"] == "CANCELLED"
    assert mgr.get_status()["running_count"] == 0
