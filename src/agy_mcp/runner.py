"""Subprocess execution, stream-json live progress, git diff detection, and cleanup for agy."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from agy_mcp.config import PolicyError, ServerConfig

TEMP_PROMPT_DIR_NAME = ".agy-mcp-tmp"
MAX_STDERR_CHARS = 2000
STREAM_READ_LIMIT = 16 * 1024 * 1024  # 16 MiB per NDJSON line
READONLY_PROMPT_PREFIX = (
    "READ-ONLY MODE: Do not create, modify, or delete any files, and do not create an "
    "implementation_plan.md artifact or ask for plan approval. Provide your complete answer directly "
    "in your final response.\n\n"
)


@dataclass(frozen=True)
class AgyRequest:
    prompt: str
    cwd: Path
    mode: str
    model: str | None = None
    effort: str | None = None
    sandbox: bool = True
    conversation_id: str | None = None
    add_dirs: tuple[Path, ...] = ()
    json_schema: str | None = None
    timeout_sec: int = 300
    disable_slash_commands: bool = False


@dataclass(frozen=True)
class ProgressUpdate:
    step: int
    message: str
    conversation_id: str | None = None
    tool_name: str | None = None
    state: str | None = None


ProgressCallback = Callable[[ProgressUpdate], Awaitable[None] | None]


def normalize_json_schema(schema: str | dict[str, Any] | None) -> str | None:
    if schema is None:
        return None
    if isinstance(schema, dict):
        return json.dumps(schema, ensure_ascii=False)
    cleaned = schema.strip()
    if not cleaned:
        return None
    return cleaned


def build_agy_argv(
    config: ServerConfig,
    request: AgyRequest,
    effective_prompt: str,
    output_format: str = "stream-json",
) -> list[str]:
    """Construct argv list for agy without shell interpolation."""
    argv: list[str] = [
        config.agy_bin,
        "-p",
        effective_prompt,
        "--output-format",
        output_format,
        "--print-timeout",
        f"{request.timeout_sec}s",
    ]
    # 'readonly' omits --mode so agy runs in its strictest default headless permission mode
    # (read tools allowed; file edits and shell commands require interactive approval and are blocked)
    # without triggering --mode plan's interactive implementation_plan.md approval workflow.
    if request.mode != "readonly":
        argv.extend(["--mode", request.mode])
    if request.sandbox:
        argv.append("--sandbox")
    if request.conversation_id:
        argv.extend(["--conversation", request.conversation_id])
    if request.model:
        argv.extend(["--model", request.model])
    if request.effort:
        argv.extend(["--effort", request.effort])
    if request.json_schema:
        argv.extend(["--json-schema", request.json_schema])
    if request.disable_slash_commands:
        argv.append("--disable-slash-commands")
    for extra_dir in request.add_dirs:
        argv.extend(["--add-dir", str(extra_dir)])
    return argv


def parse_agy_json_output(stdout: str) -> dict[str, Any] | None:
    """Parse agy json or stream-json output, tolerating leading/trailing log lines."""
    text = stdout.strip()
    if not text:
        return None

    # Check stream-json NDJSON lines first for a {"event": "result", "result": {...}} envelope.
    last_result: dict[str, Any] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            if obj.get("event") == "result" and isinstance(obj.get("result"), dict):
                last_result = obj["result"]
            elif "event" not in obj and ("status" in obj or "response" in obj or "conversation_id" in obj):
                last_result = obj
    if last_result is not None:
        return last_result

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    last_obj: dict[str, Any] | None = None
    idx = 0
    length = len(text)
    while idx < length:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(text, brace)
            if isinstance(obj, dict):
                if obj.get("event") == "result" and isinstance(obj.get("result"), dict):
                    last_obj = obj["result"]
                else:
                    last_obj = obj
            idx = end_idx
        except json.JSONDecodeError:
            idx = brace + 1
    return last_obj


def _summarize_tool_target(tool_info: Any) -> str:
    if not isinstance(tool_info, dict):
        return ""
    params = tool_info.get("parameters")
    if not isinstance(params, dict):
        return ""
    for key in ("Path", "TargetFile", "FilePath", "DirectoryPath", "CommandLine", "Query", "query"):
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            compact = " ".join(val.split())
            if len(compact) > 60:
                compact = compact[:57] + "..."
            return f" ({compact})"
    return ""


def parse_stream_event(
    raw_line: str,
    seen_active_responses: set[int],
) -> tuple[ProgressUpdate | None, dict[str, Any] | None, str | None]:
    """Parse one line of agy stream-json output.

    Returns (progress_update, final_result_dict, discovered_conversation_id).
    """
    stripped = raw_line.strip()
    if not stripped.startswith("{"):
        return None, None, None
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        return None, None, None
    if not isinstance(obj, dict):
        return None, None, None

    event = obj.get("event")
    if event == "init":
        conv_id = obj.get("conversation_id")
        short_id = conv_id[:8] if isinstance(conv_id, str) and conv_id else "unknown"
        return (
            ProgressUpdate(
                step=0,
                message=f"Initialized Antigravity session ({short_id})",
                conversation_id=conv_id if isinstance(conv_id, str) else None,
                state="INIT",
            ),
            None,
            conv_id if isinstance(conv_id, str) else None,
        )

    if event == "step_update":
        su = obj.get("step_update")
        if not isinstance(su, dict):
            return None, None, None
        conv_id = su.get("conversation_id") if isinstance(su.get("conversation_id"), str) else None
        step_idx = int(su.get("step_index") or 0)
        state = str(su.get("state") or "")
        step_type = str(su.get("step_type") or "")

        if step_type == "tool":
            tool_name = str(su.get("tool_name") or "tool")
            target = _summarize_tool_target(su.get("tool_info"))
            if state == "ACTIVE":
                return (
                    ProgressUpdate(
                        step=step_idx,
                        message=f"Step {step_idx}: running {tool_name}{target}",
                        conversation_id=conv_id,
                        tool_name=tool_name,
                        state=state,
                    ),
                    None,
                    conv_id,
                )
            if state == "DONE":
                dur = su.get("duration_seconds")
                dur_part = f" ({dur:.1f}s)" if isinstance(dur, (int, float)) else ""
                return (
                    ProgressUpdate(
                        step=step_idx,
                        message=f"Step {step_idx}: completed {tool_name}{dur_part}",
                        conversation_id=conv_id,
                        tool_name=tool_name,
                        state=state,
                    ),
                    None,
                    conv_id,
                )
            return None, None, conv_id

        if step_type == "agent_response":
            # Avoid emitting a progress event for every token text_delta; report start & completion once.
            if state == "ACTIVE" and step_idx not in seen_active_responses:
                seen_active_responses.add(step_idx)
                return (
                    ProgressUpdate(
                        step=step_idx,
                        message=f"Step {step_idx}: drafting response",
                        conversation_id=conv_id,
                        state=state,
                    ),
                    None,
                    conv_id,
                )
            if state == "DONE":
                dur = su.get("duration_seconds")
                dur_part = f" ({dur:.1f}s)" if isinstance(dur, (int, float)) else ""
                return (
                    ProgressUpdate(
                        step=step_idx,
                        message=f"Step {step_idx}: model turn completed{dur_part}",
                        conversation_id=conv_id,
                        state=state,
                    ),
                    None,
                    conv_id,
                )
            return None, None, conv_id

        return None, None, conv_id

    if event == "result" and isinstance(obj.get("result"), dict):
        res = obj["result"]
        conv_id = res.get("conversation_id") if isinstance(res.get("conversation_id"), str) else None
        return None, res, conv_id

    # Fallback: single plain JSON object (e.g. non-streaming agy or mock script)
    if event is None and ("status" in obj or "response" in obj):
        conv_id = obj.get("conversation_id") if isinstance(obj.get("conversation_id"), str) else None
        return None, obj, conv_id

    return None, None, None


async def _emit_progress(callback: ProgressCallback | None, update: ProgressUpdate) -> None:
    if callback is None:
        return
    try:
        maybe_coro = callback(update)
        if inspect.isawaitable(maybe_coro):
            await maybe_coro
    except Exception:
        # Progress reporting must never interrupt tool execution
        pass


def _tail_text(text: str, limit: int = MAX_STDERR_CHARS) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return "...[truncated]...\n" + cleaned[-limit:]


async def terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Terminate a subprocess and its children reliably on Windows and POSIX."""
    if proc.returncode is not None:
        return

    if os.name == "nt":
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(proc.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5.0)
        except (OSError, asyncio.TimeoutError):
            pass

    if proc.returncode is None:
        try:
            proc.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                return
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass


def _file_fingerprint(cwd: Path, rel_path: str) -> tuple[int, int] | None:
    """Return (mtime_ns, size) for a file relative to cwd, or None if missing."""
    try:
        stat = (cwd / rel_path).stat()
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def _parse_porcelain_path(line: str) -> tuple[str, str]:
    status = line[:2]
    path_part = line[3:].strip()
    if " -> " in path_part:
        path_part = path_part.split(" -> ", 1)[1].strip()
    if path_part.startswith('"') and path_part.endswith('"'):
        path_part = path_part[1:-1]
    return status, path_part


async def git_status_snapshot(cwd: Path) -> dict[str, tuple[str, tuple[int, int] | None]] | None:
    """Capture git status entries + file fingerprints for a repo, or None if not a git repo."""
    git_bin = shutil.which("git")
    if not git_bin:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            git_bin,
            "status",
            "--porcelain=v1",
            "-uall",
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
        )
        stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=10.0)
    except (OSError, asyncio.TimeoutError):
        return None

    if proc.returncode != 0:
        return None

    snapshot: dict[str, tuple[str, tuple[int, int] | None]] = {}
    for raw_line in stdout_b.decode("utf-8", errors="replace").splitlines():
        if len(raw_line) < 4:
            continue
        status, rel_path = _parse_porcelain_path(raw_line)
        if rel_path.startswith(TEMP_PROMPT_DIR_NAME + "/") or rel_path == TEMP_PROMPT_DIR_NAME:
            continue
        snapshot[rel_path] = (status, _file_fingerprint(cwd, rel_path))
    return snapshot


def diff_git_snapshots(
    before: dict[str, tuple[str, tuple[int, int] | None]] | None,
    after: dict[str, tuple[str, tuple[int, int] | None]] | None,
) -> list[str]:
    """Compute human-readable list of files modified/added/deleted during an agy run."""
    if before is None or after is None:
        return []

    changed: list[str] = []
    all_paths = sorted(set(before.keys()) | set(after.keys()))
    for path in all_paths:
        prev = before.get(path)
        curr = after.get(path)
        if curr is not None and prev != curr:
            status = curr[0].strip() or "M"
            changed.append(f"{status} {path}")
        elif curr is None and prev is not None:
            changed.append(f"CLEARED {path}")
    return changed


def _prepare_prompt_file(cwd: Path, prompt: str) -> tuple[str, Path]:
    tmp_dir = cwd / TEMP_PROMPT_DIR_NAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    filename = f"prompt-{uuid.uuid4().hex[:12]}.md"
    prompt_file = tmp_dir / filename
    prompt_file.write_text(prompt, encoding="utf-8")
    rel_display = f"{TEMP_PROMPT_DIR_NAME}/{filename}"
    wrapper_prompt = (
        f"Read the complete task instructions from `{rel_display}` and execute them carefully. "
        f"Do not modify or commit `{rel_display}`."
    )
    return wrapper_prompt, prompt_file


def _cleanup_prompt_file(prompt_file: Path | None) -> None:
    if prompt_file is None:
        return
    try:
        if prompt_file.exists():
            prompt_file.unlink()
        parent = prompt_file.parent
        if parent.name == TEMP_PROMPT_DIR_NAME and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


async def _stream_process_output(
    proc: asyncio.subprocess.Process,
    on_progress: ProgressCallback | None,
) -> tuple[str, str, dict[str, Any] | None, str | None]:
    """Read stdout NDJSON stream line-by-line while draining stderr concurrently."""
    stdout_lines: list[str] = []
    seen_active_responses: set[int] = set()
    final_result: dict[str, Any] | None = None
    discovered_conv_id: str | None = None

    async def _read_stdout() -> None:
        nonlocal final_result, discovered_conv_id
        assert proc.stdout is not None
        while True:
            raw_bytes = await proc.stdout.readline()
            if not raw_bytes:
                break
            line = raw_bytes.decode("utf-8", errors="replace")
            stdout_lines.append(line)
            progress, result_obj, conv_id = parse_stream_event(line, seen_active_responses)
            if conv_id:
                discovered_conv_id = conv_id
            if progress is not None:
                await _emit_progress(on_progress, progress)
            if result_obj is not None:
                final_result = result_obj

    async def _read_stderr() -> str:
        assert proc.stderr is not None
        data = await proc.stderr.read()
        return data.decode("utf-8", errors="replace")

    stderr_task = asyncio.create_task(_read_stderr())
    try:
        await _read_stdout()
        stderr_text = await stderr_task
        await proc.wait()
    except BaseException:
        stderr_task.cancel()
        try:
            await stderr_task
        except (asyncio.CancelledError, Exception):
            pass
        raise

    return "".join(stdout_lines), stderr_text, final_result, discovered_conv_id


async def execute_agy(
    config: ServerConfig,
    request: AgyRequest,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Run agy once with stream-json progress reporting and return a structured result dict."""
    started = time.monotonic()
    before_git = await git_status_snapshot(request.cwd)

    prompt_file: Path | None = None
    full_prompt = (
        READONLY_PROMPT_PREFIX + request.prompt
        if request.mode == "readonly"
        else request.prompt
    )
    effective_prompt = full_prompt
    if len(full_prompt) > config.long_prompt_threshold:
        effective_prompt, prompt_file = _prepare_prompt_file(request.cwd, full_prompt)

    argv = build_agy_argv(config, request, effective_prompt, output_format="stream-json")
    proc: asyncio.subprocess.Process | None = None

    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(request.cwd),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
                limit=STREAM_READ_LIMIT,
            )
        except FileNotFoundError:
            return {
                "ok": False,
                "conversation_id": request.conversation_id,
                "status": "ERROR",
                "response": "",
                "changed_files": [],
                "duration_seconds": round(time.monotonic() - started, 2),
                "num_turns": 0,
                "usage": None,
                "error": f"agy executable not found: {config.agy_bin}",
            }
        except OSError as exc:
            return {
                "ok": False,
                "conversation_id": request.conversation_id,
                "status": "ERROR",
                "response": "",
                "changed_files": [],
                "duration_seconds": round(time.monotonic() - started, 2),
                "num_turns": 0,
                "usage": None,
                "error": f"Failed to launch agy: {exc}",
            }

        # Give agy --print-timeout a 15s grace period to flush its final result event before hard kill
        hard_timeout = request.timeout_sec + 15
        try:
            stdout_text, stderr_text, streamed_result, discovered_conv_id = await asyncio.wait_for(
                _stream_process_output(proc, on_progress),
                timeout=hard_timeout,
            )
        except asyncio.TimeoutError:
            await terminate_process_tree(proc)
            after_git = await git_status_snapshot(request.cwd) if before_git is not None else None
            return {
                "ok": False,
                "conversation_id": request.conversation_id,
                "status": "TIMEOUT",
                "response": "",
                "changed_files": diff_git_snapshots(before_git, after_git),
                "duration_seconds": round(time.monotonic() - started, 2),
                "num_turns": 0,
                "usage": None,
                "error": f"agy timed out after {request.timeout_sec}s (hard kill at {hard_timeout}s).",
            }
        except asyncio.CancelledError:
            await terminate_process_tree(proc)
            raise

        parsed = streamed_result if streamed_result is not None else parse_agy_json_output(stdout_text)
        elapsed = round(time.monotonic() - started, 2)
        after_git = await git_status_snapshot(request.cwd) if before_git is not None else None
        changed_files = diff_git_snapshots(before_git, after_git)

        if parsed is not None:
            raw_status = str(parsed.get("status") or ("SUCCESS" if proc.returncode == 0 else "ERROR"))
            ok = proc.returncode == 0 and raw_status.upper() not in ("ERROR", "FAILED", "TIMEOUT", "CANCELLED")
            error_msg = None
            if not ok:
                error_msg = (
                    parsed.get("error")
                    or _tail_text(stderr_text)
                    or f"agy exited with code {proc.returncode} (status={raw_status})"
                )
            return {
                "ok": ok,
                "conversation_id": parsed.get("conversation_id") or discovered_conv_id or request.conversation_id,
                "status": raw_status,
                "response": parsed.get("response") or "",
                "changed_files": changed_files,
                "duration_seconds": (
                    parsed.get("duration_seconds") if parsed.get("duration_seconds") is not None else elapsed
                ),
                "num_turns": parsed.get("num_turns"),
                "usage": parsed.get("usage"),
                "error": error_msg,
            }

        if proc.returncode == 0:
            return {
                "ok": True,
                "conversation_id": discovered_conv_id or request.conversation_id,
                "status": "SUCCESS",
                "response": stdout_text.strip(),
                "changed_files": changed_files,
                "duration_seconds": elapsed,
                "num_turns": None,
                "usage": None,
                "error": None,
            }

        err_detail = _tail_text(stderr_text) or _tail_text(stdout_text) or f"agy exited with code {proc.returncode}"
        return {
            "ok": False,
            "conversation_id": discovered_conv_id or request.conversation_id,
            "status": "ERROR",
            "response": "",
            "changed_files": changed_files,
            "duration_seconds": elapsed,
            "num_turns": 0,
            "usage": None,
            "error": f"exit_code={proc.returncode}: {err_detail}",
        }
    finally:
        _cleanup_prompt_file(prompt_file)


async def list_agy_models(config: ServerConfig, timeout_sec: int = 20) -> dict[str, Any]:
    """Run `agy models` to report available models for agy_info / doctor."""
    try:
        proc = await asyncio.create_subprocess_exec(
            config.agy_bin,
            "models",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        return {"ok": False, "output": "", "error": f"Failed to run agy models: {exc}"}

    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        await terminate_process_tree(proc)
        return {"ok": False, "output": "", "error": f"agy models timed out after {timeout_sec}s"}

    stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_b.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        return {
            "ok": False,
            "output": stdout_text,
            "error": _tail_text(stderr_text) or f"exit_code={proc.returncode}",
        }
    return {"ok": True, "output": stdout_text, "error": None}


def validate_add_dirs(config: ServerConfig, add_dirs: list[str] | None) -> tuple[Path, ...]:
    if not add_dirs:
        return ()
    validated: list[Path] = []
    for idx, raw_dir in enumerate(add_dirs):
        validated.append(config.validate_directory(raw_dir, field_name=f"add_dirs[{idx}]"))
    return tuple(validated)


def build_error_result(error: str, conversation_id: str | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "conversation_id": conversation_id,
        "status": "POLICY_ERROR" if isinstance(error, PolicyError) else "ERROR",
        "response": "",
        "changed_files": [],
        "duration_seconds": 0.0,
        "num_turns": 0,
        "usage": None,
        "error": str(error),
    }
