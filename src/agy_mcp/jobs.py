"""In-memory async background job manager with live stream-json progress tracking."""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from agy_mcp.audit import AuditLogger
from agy_mcp.config import PolicyError, ServerConfig
from agy_mcp.runner import AgyRequest, ProgressUpdate, execute_agy

MAX_JOB_HISTORY = 50
MAX_RECENT_EVENTS = 10


@dataclass
class JobRecord:
    job_id: str
    cwd: str
    mode: str
    model: str | None
    effort: str | None
    sandbox: bool
    prompt_preview: str
    started_at: str
    started_monotonic: float
    status: str = "running"  # running | completed | failed | cancelled
    finished_at: str | None = None
    conversation_id: str | None = None
    latest_step: int = 0
    latest_message: str | None = None
    recent_events: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    def record_progress(self, update: ProgressUpdate) -> None:
        if update.conversation_id:
            self.conversation_id = update.conversation_id
        self.latest_step = update.step
        self.latest_message = update.message
        self.recent_events.append(update.message)
        if len(self.recent_events) > MAX_RECENT_EVENTS:
            del self.recent_events[:-MAX_RECENT_EVENTS]

    def to_summary_dict(self, include_result: bool = True) -> dict[str, Any]:
        elapsed = (
            self.result.get("duration_seconds")
            if self.result and self.result.get("duration_seconds") is not None
            else round(time.monotonic() - self.started_monotonic, 2)
        )
        conv_id = (
            self.result.get("conversation_id")
            if self.result and self.result.get("conversation_id")
            else self.conversation_id
        )
        data: dict[str, Any] = {
            "ok": self.status in ("running", "completed"),
            "job_id": self.job_id,
            "status": self.status,
            "conversation_id": conv_id,
            "cwd": self.cwd,
            "mode": self.mode,
            "model": self.model,
            "effort": self.effort,
            "sandbox": self.sandbox,
            "prompt_preview": self.prompt_preview,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_seconds": elapsed,
            "latest_step": self.latest_step,
            "latest_message": self.latest_message,
        }
        if include_result:
            data["recent_events"] = list(self.recent_events)
            data["result"] = self.result
        elif self.result is not None:
            data["error"] = self.result.get("error")
        return data


class JobManager:
    """Tracks background agy tasks with concurrency limits, live progress, and clean shutdown."""

    def __init__(
        self,
        config: ServerConfig,
        audit: AuditLogger,
        executor: Callable[..., Awaitable[dict[str, Any]]] = execute_agy,
    ) -> None:
        self.config = config
        self.audit = audit
        self.executor = executor
        self._jobs: dict[str, JobRecord] = {}

    def _running_count(self) -> int:
        return sum(1 for job in self._jobs.values() if job.status == "running")

    def _evict_old_jobs(self) -> None:
        if len(self._jobs) <= MAX_JOB_HISTORY:
            return
        finished = [j for j in self._jobs.values() if j.status != "running"]
        finished.sort(key=lambda j: j.started_monotonic)
        while len(self._jobs) > MAX_JOB_HISTORY and finished:
            oldest = finished.pop(0)
            self._jobs.pop(oldest.job_id, None)

    def _executor_accepts_progress(self) -> bool:
        try:
            sig = inspect.signature(self.executor)
        except (TypeError, ValueError):
            return False
        if "on_progress" in sig.parameters:
            return True
        return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())

    def start_job(self, request: AgyRequest) -> dict[str, Any]:
        if self._running_count() >= self.config.max_concurrent_jobs:
            raise PolicyError(
                f"Maximum concurrent background jobs ({self.config.max_concurrent_jobs}) reached. "
                "Wait for an existing job to finish or cancel one with agy_cancel_job."
            )

        job_id = f"job-{uuid.uuid4().hex[:10]}"
        record = JobRecord(
            job_id=job_id,
            cwd=str(request.cwd),
            mode=request.mode,
            model=request.model,
            effort=request.effort,
            sandbox=request.sandbox,
            prompt_preview=" ".join(request.prompt.split())[:120],
            started_at=datetime.now(timezone.utc).isoformat(),
            started_monotonic=time.monotonic(),
            conversation_id=request.conversation_id,
        )
        self._jobs[job_id] = record
        self._evict_old_jobs()

        accepts_progress = self._executor_accepts_progress()

        async def _runner() -> None:
            try:
                if accepts_progress:
                    res = await self.executor(self.config, request, on_progress=record.record_progress)
                else:
                    res = await self.executor(self.config, request)
                record.result = res
                if res.get("conversation_id"):
                    record.conversation_id = res["conversation_id"]
                record.status = "completed" if res.get("ok") else "failed"
            except asyncio.CancelledError:
                record.status = "cancelled"
                record.result = {
                    "ok": False,
                    "conversation_id": record.conversation_id or request.conversation_id,
                    "status": "CANCELLED",
                    "response": "",
                    "changed_files": [],
                    "duration_seconds": round(time.monotonic() - record.started_monotonic, 2),
                    "num_turns": 0,
                    "usage": None,
                    "error": "Job was cancelled.",
                }
                raise
            except Exception as exc:  # pragma: no cover - defensive fallback
                record.status = "failed"
                record.result = {
                    "ok": False,
                    "conversation_id": record.conversation_id or request.conversation_id,
                    "status": "ERROR",
                    "response": "",
                    "changed_files": [],
                    "duration_seconds": round(time.monotonic() - record.started_monotonic, 2),
                    "num_turns": 0,
                    "usage": None,
                    "error": f"Unexpected background job error: {exc}",
                }
            finally:
                record.finished_at = datetime.now(timezone.utc).isoformat()
                if record.result is not None:
                    self.audit.record(
                        tool="agy_start_job",
                        job_id=record.job_id,
                        cwd=str(request.cwd),
                        prompt=request.prompt,
                        mode=request.mode,
                        model=request.model,
                        effort=request.effort,
                        sandbox=request.sandbox,
                        result=record.result,
                    )

        record.task = asyncio.create_task(_runner(), name=f"agy-{job_id}")
        return record.to_summary_dict(include_result=False)

    def get_status(self, job_id: str | None = None) -> dict[str, Any]:
        if not job_id or job_id.strip() == "":
            jobs = sorted(self._jobs.values(), key=lambda j: j.started_monotonic, reverse=True)
            return {
                "ok": True,
                "running_count": self._running_count(),
                "total_count": len(jobs),
                "jobs": [j.to_summary_dict(include_result=False) for j in jobs],
            }

        record = self._jobs.get(job_id.strip())
        if record is None:
            return {
                "ok": False,
                "job_id": job_id,
                "status": "NOT_FOUND",
                "error": f"Unknown job_id: {job_id}",
            }
        return record.to_summary_dict(include_result=True)

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        record = self._jobs.get(job_id.strip())
        if record is None:
            return {
                "ok": False,
                "job_id": job_id,
                "status": "NOT_FOUND",
                "error": f"Unknown job_id: {job_id}",
            }
        if record.status != "running" or record.task is None or record.task.done():
            return {
                "ok": True,
                "job_id": record.job_id,
                "status": record.status,
                "message": f"Job is already {record.status}.",
                "result": record.result,
            }

        record.task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(record.task), timeout=10.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        if record.status == "running":
            record.status = "cancelled"
            record.finished_at = datetime.now(timezone.utc).isoformat()
            record.result = {
                "ok": False,
                "conversation_id": record.conversation_id,
                "status": "CANCELLED",
                "response": "",
                "changed_files": [],
                "duration_seconds": round(time.monotonic() - record.started_monotonic, 2),
                "num_turns": 0,
                "usage": None,
                "error": "Job was cancelled before execution began.",
            }
        return record.to_summary_dict(include_result=True)

    async def shutdown_all(self) -> None:
        running = [j for j in self._jobs.values() if j.status == "running" and j.task is not None]
        for job in running:
            if job.task and not job.task.done():
                job.task.cancel()
        if running:
            await asyncio.gather(
                *(j.task for j in running if j.task is not None),
                return_exceptions=True,
            )
