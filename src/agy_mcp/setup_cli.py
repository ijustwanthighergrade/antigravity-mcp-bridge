"""CLI helper subcommands: `agy-mcp setup` and `agy-mcp doctor`."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from agy_mcp import __version__
from agy_mcp.config import ServerConfig
from agy_mcp.runner import list_agy_models

SUPPORTED_CLIENTS = ("codex", "claude", "cursor", "vscode", "json")

CODEX_SKILL_CONTENT = """---
name: agy-delegation
description: >-
  Use when delegating coding, code review, research, or parallel worktree tasks
  to Google Antigravity CLI via the `agy` MCP server (`agy_run`, `agy_review`,
  `agy_resume`, `agy_start_job`, `agy_job_status`, `agy_cancel_job`, `agy_info`).
---

# Delegating Work to Antigravity (`agy` MCP)

## Tool Selection

1. **Read-only planning, architecture review, bug investigation, or second opinion**:
   - Call `agy_review(prompt=..., cwd=...)` (runs in strict read-only headless mode with sandbox; replies directly inline without modifying files).
2. **Implementation, refactoring, and running tests**:
   - Call `agy_run(prompt=..., cwd=...)` (defaults to `--mode auto` + `sandbox=True`).
   - Pass `mode="accept-edits"` only if you want file edits without shell commands.
3. **Follow-up fixes or questions on an earlier run**:
   - Call `agy_resume(conversation_id=..., prompt=..., cwd=...)` using the `conversation_id` returned by `agy_run` or `agy_review`.
   - Prefer `agy_resume` over starting a brand-new `agy_run` when asking Antigravity to fix issues in its own changes.
4. **Long-running tasks (> 5 minutes) or parallel worktrees**:
   - Call `agy_start_job(...)`, poll with `agy_job_status(job_id=...)`, and cancel if needed with `agy_cancel_job(job_id=...)`.
5. **Checking available models or policy limits**:
   - Call `agy_info(include_models=True)`.

## Operating Rules

- **Always pass an explicit absolute `cwd`** matching the exact target repo or git worktree.
- **Avoid concurrent edits to the same files**: Do not edit the same files yourself while `agy_run` or `agy_start_job` is running in that directory. Use separate git worktrees for parallel work.
- **Always verify after `agy_run` / `agy_resume`**: Inspect `changed_files` in the tool response and run `git diff` / tests yourself before accepting the work.
- **Request structured output when helpful**: Pass `json_schema` (JSON string or dict) to `agy_review` or `agy_run` when you want machine-parseable findings.
"""


def _server_script_path() -> Path:
    return (Path(__file__).resolve().parent / "server.py").resolve()


def _toml_literal(value: str) -> str:
    if "'" not in value:
        return f"'{value}'"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_env_dict(
    *,
    roots: str,
    agy_bin: str | None,
    allow_unsandboxed: bool,
    timeout_sec: int,
    max_timeout_sec: int,
    max_concurrent_jobs: int,
) -> dict[str, str]:
    env: dict[str, str] = {}
    if agy_bin:
        env["AGY_BIN"] = agy_bin
    if roots:
        env["AGY_ALLOWED_ROOTS"] = roots
    env["AGY_ALLOW_UNSANDBOXED"] = "true" if allow_unsandboxed else "false"
    env["AGY_DEFAULT_TIMEOUT_SEC"] = str(timeout_sec)
    env["AGY_MAX_TIMEOUT_SEC"] = str(max_timeout_sec)
    env["AGY_MAX_CONCURRENT_JOBS"] = str(max_concurrent_jobs)
    return env


def render_codex_toml(
    *,
    python_bin: str,
    server_script: str,
    env: dict[str, str],
    tool_timeout_sec: float = 600.0,
) -> str:
    lines = [
        "[mcp_servers.agy]",
        f"command = {_toml_literal(python_bin)}",
        f"args = [{_toml_literal(server_script)}]",
        "startup_timeout_sec = 30.0",
        f"tool_timeout_sec = {tool_timeout_sec}",
        "",
        "[mcp_servers.agy.env]",
    ]
    for key, val in env.items():
        lines.append(f"{key} = {_toml_literal(val)}")
    return "\n".join(lines) + "\n"


def render_mcp_json(
    *,
    client: str,
    python_bin: str,
    server_script: str,
    env: dict[str, str],
) -> dict[str, Any]:
    if client == "vscode":
        return {
            "servers": {
                "agy": {
                    "type": "stdio",
                    "command": python_bin,
                    "args": [server_script],
                    "env": env,
                }
            }
        }
    return {
        "mcpServers": {
            "agy": {
                "command": python_bin,
                "args": [server_script],
                "env": env,
            }
        }
    }


def render_claude_cli_command(
    *,
    python_bin: str,
    server_script: str,
    env: dict[str, str],
) -> str:
    parts = ["claude", "mcp", "add", "agy"]
    for key, val in env.items():
        parts.extend(["-e", f'{key}="{val}"'])
    parts.extend(["--", f'"{python_bin}"', f'"{server_script}"'])
    return " ".join(parts)


def _merge_json_config(target_path: Path, client: str, payload: dict[str, Any], force: bool) -> str:
    top_key = "servers" if client == "vscode" else "mcpServers"
    existing: dict[str, Any] = {}
    if target_path.exists():
        raw = target_path.read_text(encoding="utf-8").strip()
        if raw:
            loaded = json.loads(raw)
            if not isinstance(loaded, dict):
                raise ValueError(f"{target_path} does not contain a JSON object.")
            existing = loaded

    section = existing.setdefault(top_key, {})
    if not isinstance(section, dict):
        raise ValueError(f"Key '{top_key}' in {target_path} is not a JSON object.")
    if "agy" in section and not force:
        return f"Skipped: 'agy' already exists in {target_path} (pass --force to overwrite)."

    section["agy"] = payload[top_key]["agy"]
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return f"Wrote MCP server 'agy' to {target_path}"


def _write_codex_toml(target_path: Path, snippet: str, force: bool) -> str:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        content = target_path.read_text(encoding="utf-8")
        has_agy = re.search(r"^\s*\[mcp_servers\.agy\]\s*$", content, flags=re.MULTILINE) is not None
        if has_agy:
            if not force:
                return f"Skipped: [mcp_servers.agy] already exists in {target_path} (pass --force to replace)."
            # Remove existing [mcp_servers.agy] and [mcp_servers.agy.env] sections cleanly
            content = re.sub(
                r"(?ms)^\[mcp_servers\.agy(?:\.env)?\]\r?\n(?:(?!^\[).*\r?\n?)*",
                "",
                content,
            ).rstrip()
            updated = (content + "\n\n" + snippet) if content else snippet
        else:
            separator = "\n\n" if content.strip() else ""
            updated = content.rstrip() + separator + snippet
    else:
        updated = snippet

    target_path.write_text(updated, encoding="utf-8")
    return f"Wrote [mcp_servers.agy] to {target_path}"


def install_codex_skill(home_dir: Path | None = None, force: bool = False) -> str:
    base = home_dir if home_dir is not None else Path.home()
    skill_path = base / ".codex" / "skills" / "agy-delegation" / "SKILL.md"
    if skill_path.exists() and not force:
        return f"Skipped: {skill_path} already exists (pass --force to overwrite)."
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(CODEX_SKILL_CONTENT, encoding="utf-8")
    return f"Installed Codex delegation skill at {skill_path}"


def run_setup(args: argparse.Namespace) -> int:
    cfg = ServerConfig.from_env()
    python_bin = str(Path(sys.executable).resolve())
    server_script = str(_server_script_path())
    roots = args.roots.strip() if args.roots else str(Path.cwd().resolve())

    agy_bin: str | None = args.agy_bin.strip() if args.agy_bin else None
    if not agy_bin and cfg.agy_bin and Path(cfg.agy_bin).exists():
        agy_bin = cfg.agy_bin

    env = build_env_dict(
        roots=roots,
        agy_bin=agy_bin,
        allow_unsandboxed=bool(args.allow_unsandboxed),
        timeout_sec=args.timeout_sec,
        max_timeout_sec=args.max_timeout_sec,
        max_concurrent_jobs=args.max_concurrent_jobs,
    )

    client: str = args.client
    target_dir = Path(args.target_dir).resolve() if args.target_dir else Path.cwd().resolve()

    if client == "codex":
        snippet = render_codex_toml(
            python_bin=python_bin,
            server_script=server_script,
            env=env,
            tool_timeout_sec=max(600.0, float(args.timeout_sec) + 60.0),
        )
        if args.write:
            codex_config = Path(args.config_path).expanduser().resolve() if args.config_path else (
                Path.home() / ".codex" / "config.toml"
            )
            print(_write_codex_toml(codex_config, snippet, force=args.force))
        else:
            print("# Add this to ~/.codex/config.toml (or rerun with --write):")
            print(snippet, end="")
    else:
        payload = render_mcp_json(
            client=client,
            python_bin=python_bin,
            server_script=server_script,
            env=env,
        )
        if args.write:
            if args.config_path:
                out_path = Path(args.config_path).expanduser().resolve()
            elif client == "claude":
                out_path = target_dir / ".mcp.json"
            elif client == "cursor":
                out_path = target_dir / ".cursor" / "mcp.json"
            elif client == "vscode":
                out_path = target_dir / ".vscode" / "mcp.json"
            else:
                out_path = target_dir / "mcp-servers.json"
            print(_merge_json_config(out_path, client, payload, force=args.force))
        else:
            if client == "claude":
                print("# Option A: Claude Code CLI one-liner:")
                print(render_claude_cli_command(python_bin=python_bin, server_script=server_script, env=env))
                print("\n# Option B: .mcp.json (or rerun with --write):")
            print(json.dumps(payload, indent=2, ensure_ascii=False))

    if args.install_skill:
        print(install_codex_skill(force=args.force))

    return 0


def run_doctor(args: argparse.Namespace) -> int:
    cfg = ServerConfig.from_env()
    info = cfg.to_public_dict()
    checks: list[tuple[str, bool, str]] = [
        ("agy-mcp version", True, __version__),
        ("Python executable", True, str(Path(sys.executable).resolve())),
        ("MCP server script", _server_script_path().exists(), str(_server_script_path())),
        ("agy binary", bool(info["agy_bin_exists"]), str(info["agy_bin"])),
        ("git available", shutil.which("git") is not None, shutil.which("git") or "not found (changed_files disabled)"),
        (
            "AGY_ALLOWED_ROOTS",
            True,
            os.pathsep.join(info["allowed_roots"]) if info["allowed_roots"] else "(unrestricted — set AGY_ALLOWED_ROOTS in config)",
        ),
        ("AGY_ALLOW_UNSANDBOXED", True, str(info["allow_unsandboxed"])),
    ]

    models_res: dict[str, Any] | None = None
    if not args.skip_models and info["agy_bin_exists"]:
        models_res = asyncio.run(list_agy_models(cfg, timeout_sec=20))
        checks.append(
            (
                "agy models check",
                bool(models_res["ok"]),
                "OK" if models_res["ok"] else str(models_res.get("error")),
            )
        )

    all_ok = all(ok for _, ok, _ in checks)
    for label, ok, detail in checks:
        marker = "OK  " if ok else "FAIL"
        print(f"[{marker}] {label}: {detail}")

    if models_res and models_res["ok"] and args.verbose:
        print("\nAvailable models:")
        print(models_res["output"])

    return 0 if all_ok else 1


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agy-mcp",
        description="Local MCP stdio bridge for Google Antigravity CLI (agy). Run with no arguments to start the MCP server.",
    )
    parser.add_argument("--version", action="version", version=f"agy-mcp {__version__}")
    subparsers = parser.add_subparsers(dest="subcommand")

    setup_p = subparsers.add_parser(
        "setup",
        help="Generate (or write) MCP client configuration for Codex, Claude Code, Cursor, VS Code, or generic JSON.",
    )
    setup_p.add_argument(
        "--client",
        choices=SUPPORTED_CLIENTS,
        default="codex",
        help="Target MCP client format (default: codex).",
    )
    setup_p.add_argument(
        "--roots",
        default="",
        help="Allowed workspace root(s) separated by OS path separator (default: current directory).",
    )
    setup_p.add_argument(
        "--agy-bin",
        default="",
        help="Explicit path to agy executable (auto-detected if omitted).",
    )
    setup_p.add_argument(
        "--timeout-sec",
        type=int,
        default=300,
        help="Default synchronous tool timeout in seconds (default: 300).",
    )
    setup_p.add_argument(
        "--max-timeout-sec",
        type=int,
        default=1800,
        help="Maximum allowed tool timeout in seconds (default: 1800).",
    )
    setup_p.add_argument(
        "--max-concurrent-jobs",
        type=int,
        default=4,
        help="Maximum concurrent background jobs (default: 4).",
    )
    setup_p.add_argument(
        "--allow-unsandboxed",
        action="store_true",
        help="Allow clients to pass sandbox=false (default: false).",
    )
    setup_p.add_argument(
        "--write",
        action="store_true",
        help="Write/merge configuration into the client's config file instead of only printing it.",
    )
    setup_p.add_argument(
        "--config-path",
        default="",
        help="Override destination config file path when using --write.",
    )
    setup_p.add_argument(
        "--target-dir",
        default="",
        help="Target project directory for project-scoped config files (.mcp.json, .cursor/mcp.json, .vscode/mcp.json).",
    )
    setup_p.add_argument(
        "--install-skill",
        action="store_true",
        help="Also install the Codex agy-delegation skill into ~/.codex/skills/agy-delegation/SKILL.md.",
    )
    setup_p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing 'agy' entry or skill file when using --write / --install-skill.",
    )

    doctor_p = subparsers.add_parser(
        "doctor",
        help="Check Python environment, agy binary, git, and available models.",
    )
    doctor_p.add_argument(
        "--skip-models",
        action="store_true",
        help="Skip invoking `agy models`.",
    )
    doctor_p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print full `agy models` output.",
    )

    return parser
