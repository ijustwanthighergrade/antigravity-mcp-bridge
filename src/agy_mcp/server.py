"""MCPServer exposing Google Antigravity CLI (agy) tools to any MCP stdio client."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from mcp.server.mcpserver import Context, MCPServer
from mcp_types import ToolAnnotations

from agy_mcp import __version__
from agy_mcp.audit import AuditLogger
from agy_mcp.config import PolicyError, RUN_MODES, ServerConfig, VALID_MODES
from agy_mcp.jobs import JobManager
from agy_mcp.runner import (
    AgyRequest,
    ProgressUpdate,
    execute_agy,
    list_agy_models,
    normalize_json_schema,
    validate_add_dirs,
)


def _make_progress_reporter(ctx: Context | None):
    if ctx is None:
        return None

    async def _report(update: ProgressUpdate) -> None:
        try:
            await ctx.report_progress(float(update.step), None, update.message)
        except Exception:
            pass

    return _report


def create_server(config: ServerConfig | None = None) -> tuple[MCPServer, ServerConfig, JobManager]:
    cfg = config if config is not None else ServerConfig.from_env()
    audit = AuditLogger(cfg.log_dir)
    jobs = JobManager(cfg, audit)

    @asynccontextmanager
    async def lifespan(_app: MCPServer) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await jobs.shutdown_all()

    mcp = MCPServer(
        "agy-mcp",
        version=__version__,
        instructions=(
            "Bridge for orchestrating Google Antigravity CLI (agy). "
            "Use agy_review for read-only planning/code review, agy_run for implementation and tests, "
            "agy_resume to follow up on an existing conversation_id, and agy_start_job/agy_job_status "
            "for long-running or parallel tasks. Always pass the exact target repo/worktree as cwd."
        ),
        log_level="WARNING",
        lifespan=lifespan,
    )

    def _policy_failure(exc: PolicyError, conversation_id: str | None = None) -> dict[str, Any]:
        return {
            "ok": False,
            "conversation_id": conversation_id,
            "status": "POLICY_ERROR",
            "response": "",
            "changed_files": [],
            "duration_seconds": 0.0,
            "num_turns": 0,
            "usage": None,
            "error": str(exc),
        }

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        )
    )
    async def agy_run(
        prompt: str,
        cwd: str,
        mode: str = "auto",
        model: str | None = None,
        effort: str | None = None,
        sandbox: bool = True,
        add_dirs: list[str] | None = None,
        json_schema: str | dict[str, Any] | None = None,
        timeout_sec: int | None = None,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Run an Antigravity implementation/coding task in the specified working directory.

        Defaults to mode='auto' with sandbox=True so Antigravity can edit files and run safe tests.
        Use mode='accept-edits' if you want file edits only without shell commands.
        Streams live MCP progress notifications while running and returns conversation_id, response,
        changed_files (from git status), duration_seconds, and usage.
        """
        try:
            clean_prompt = cfg.validate_prompt(prompt)
            cwd_path = cfg.validate_directory(cwd, "cwd")
            chosen_mode = cfg.validate_mode(mode, allowed=RUN_MODES, default="auto")
            chosen_model = cfg.validate_model(model)
            chosen_effort = cfg.validate_effort(effort)
            chosen_sandbox = cfg.validate_sandbox(sandbox)
            chosen_timeout = cfg.validate_timeout(timeout_sec)
            extra_dirs = validate_add_dirs(cfg, add_dirs)
            schema_str = normalize_json_schema(json_schema)
        except PolicyError as exc:
            res = _policy_failure(exc)
            audit.record(
                tool="agy_run",
                cwd=cwd,
                prompt=prompt or "",
                mode=mode,
                model=model,
                effort=effort,
                sandbox=sandbox,
                result=res,
            )
            return res

        req = AgyRequest(
            prompt=clean_prompt,
            cwd=cwd_path,
            mode=chosen_mode,
            model=chosen_model,
            effort=chosen_effort,
            sandbox=chosen_sandbox,
            add_dirs=extra_dirs,
            json_schema=schema_str,
            timeout_sec=chosen_timeout,
        )
        res = await execute_agy(cfg, req, on_progress=_make_progress_reporter(ctx))
        audit.record(
            tool="agy_run",
            cwd=str(cwd_path),
            prompt=clean_prompt,
            mode=chosen_mode,
            model=chosen_model,
            effort=chosen_effort,
            sandbox=chosen_sandbox,
            result=res,
        )
        return res

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        )
    )
    async def agy_review(
        prompt: str,
        cwd: str,
        model: str | None = None,
        effort: str | None = None,
        add_dirs: list[str] | None = None,
        json_schema: str | dict[str, Any] | None = None,
        timeout_sec: int | None = None,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Run a read-only Antigravity planning, research, or code-review task.

        Uses agy's strict default read-only headless permissions + sandbox and instructs Antigravity
        to reply directly inline without modifying files. Streams live progress notifications.
        """
        try:
            clean_prompt = cfg.validate_prompt(prompt)
            cwd_path = cfg.validate_directory(cwd, "cwd")
            chosen_model = cfg.validate_model(model)
            chosen_effort = cfg.validate_effort(effort)
            chosen_timeout = cfg.validate_timeout(timeout_sec, default_override=min(180, cfg.default_timeout_sec))
            extra_dirs = validate_add_dirs(cfg, add_dirs)
            schema_str = normalize_json_schema(json_schema)
        except PolicyError as exc:
            res = _policy_failure(exc)
            audit.record(
                tool="agy_review",
                cwd=cwd,
                prompt=prompt or "",
                mode="readonly",
                model=model,
                effort=effort,
                sandbox=True,
                result=res,
            )
            return res

        req = AgyRequest(
            prompt=clean_prompt,
            cwd=cwd_path,
            mode="readonly",
            model=chosen_model,
            effort=chosen_effort,
            sandbox=True,
            add_dirs=extra_dirs,
            json_schema=schema_str,
            timeout_sec=chosen_timeout,
        )
        res = await execute_agy(cfg, req, on_progress=_make_progress_reporter(ctx))
        audit.record(
            tool="agy_review",
            cwd=str(cwd_path),
            prompt=clean_prompt,
            mode="readonly",
            model=chosen_model,
            effort=chosen_effort,
            sandbox=True,
            result=res,
        )
        return res

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        )
    )
    async def agy_resume(
        conversation_id: str,
        prompt: str,
        cwd: str,
        mode: str = "auto",
        model: str | None = None,
        effort: str | None = None,
        sandbox: bool = True,
        json_schema: str | dict[str, Any] | None = None,
        timeout_sec: int | None = None,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Continue an existing Antigravity conversation by conversation_id for follow-up fixes or questions."""
        if not conversation_id or not conversation_id.strip():
            res = _policy_failure(PolicyError("'conversation_id' is required."))
            audit.record(
                tool="agy_resume",
                cwd=cwd,
                prompt=prompt or "",
                mode=mode,
                model=model,
                effort=effort,
                sandbox=sandbox,
                result=res,
            )
            return res

        clean_conv_id = conversation_id.strip()
        try:
            clean_prompt = cfg.validate_prompt(prompt)
            cwd_path = cfg.validate_directory(cwd, "cwd")
            chosen_mode = cfg.validate_mode(mode, allowed=VALID_MODES, default="auto")
            chosen_model = cfg.validate_model(model)
            chosen_effort = cfg.validate_effort(effort)
            chosen_sandbox = cfg.validate_sandbox(sandbox)
            chosen_timeout = cfg.validate_timeout(timeout_sec)
            schema_str = normalize_json_schema(json_schema)
        except PolicyError as exc:
            res = _policy_failure(exc, conversation_id=clean_conv_id)
            audit.record(
                tool="agy_resume",
                cwd=cwd,
                prompt=prompt or "",
                mode=mode,
                model=model,
                effort=effort,
                sandbox=sandbox,
                result=res,
            )
            return res

        req = AgyRequest(
            prompt=clean_prompt,
            cwd=cwd_path,
            mode=chosen_mode,
            model=chosen_model,
            effort=chosen_effort,
            sandbox=chosen_sandbox,
            conversation_id=clean_conv_id,
            json_schema=schema_str,
            timeout_sec=chosen_timeout,
        )
        res = await execute_agy(cfg, req, on_progress=_make_progress_reporter(ctx))
        audit.record(
            tool="agy_resume",
            cwd=str(cwd_path),
            prompt=clean_prompt,
            mode=chosen_mode,
            model=chosen_model,
            effort=chosen_effort,
            sandbox=chosen_sandbox,
            result=res,
        )
        return res

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        )
    )
    async def agy_start_job(
        prompt: str,
        cwd: str,
        mode: str = "auto",
        conversation_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        sandbox: bool = True,
        add_dirs: list[str] | None = None,
        json_schema: str | dict[str, Any] | None = None,
        timeout_sec: int | None = None,
    ) -> dict[str, Any]:
        """Start an Antigravity task asynchronously in the background and return a job_id immediately.

        Ideal for long tasks (>5 min) or running multiple Antigravity workers in parallel worktrees.
        Poll live progress and final results with agy_job_status(job_id) or stop with agy_cancel_job(job_id).
        """
        try:
            clean_prompt = cfg.validate_prompt(prompt)
            cwd_path = cfg.validate_directory(cwd, "cwd")
            chosen_mode = cfg.validate_mode(mode, allowed=VALID_MODES, default="auto")
            chosen_model = cfg.validate_model(model)
            chosen_effort = cfg.validate_effort(effort)
            chosen_sandbox = cfg.validate_sandbox(sandbox)
            chosen_timeout = cfg.validate_timeout(timeout_sec, default_override=min(900, cfg.max_timeout_sec))
            extra_dirs = validate_add_dirs(cfg, add_dirs)
            schema_str = normalize_json_schema(json_schema)
            req = AgyRequest(
                prompt=clean_prompt,
                cwd=cwd_path,
                mode=chosen_mode,
                model=chosen_model,
                effort=chosen_effort,
                sandbox=chosen_sandbox,
                conversation_id=conversation_id.strip() if conversation_id and conversation_id.strip() else None,
                add_dirs=extra_dirs,
                json_schema=schema_str,
                timeout_sec=chosen_timeout,
            )
            return jobs.start_job(req)
        except PolicyError as exc:
            return _policy_failure(exc, conversation_id=conversation_id)

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        )
    )
    async def agy_job_status(job_id: str | None = None) -> dict[str, Any]:
        """Check live progress and retrieve full output of a background job, or omit job_id to list recent jobs."""
        return jobs.get_status(job_id)

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        )
    )
    async def agy_cancel_job(job_id: str) -> dict[str, Any]:
        """Cancel a running background job and terminate its agy process tree."""
        return await jobs.cancel_job(job_id)

    @mcp.tool(
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        )
    )
    async def agy_info(include_models: bool = True) -> dict[str, Any]:
        """Inspect agy-mcp version, security policy, agy binary status, and optionally available models."""
        info: dict[str, Any] = {
            "ok": True,
            "server_version": __version__,
            "config": cfg.to_public_dict(),
            "jobs": {
                "running_count": jobs.get_status().get("running_count", 0),
                "max_concurrent_jobs": cfg.max_concurrent_jobs,
            },
        }
        if include_models:
            info["models"] = await list_agy_models(cfg)
        return info

    return mcp, cfg, jobs


def main(argv: list[str] | None = None) -> None:
    cli_args = sys.argv[1:] if argv is None else argv
    if cli_args:
        from agy_mcp.setup_cli import build_cli_parser, run_doctor, run_setup

        parser = build_cli_parser()
        parsed = parser.parse_args(cli_args)
        if parsed.subcommand == "setup":
            raise SystemExit(run_setup(parsed))
        if parsed.subcommand == "doctor":
            raise SystemExit(run_doctor(parsed))
        parser.print_help()
        raise SystemExit(0)

    mcp, _, _ = create_server()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
