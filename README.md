# antigravity-mcp-bridge (`agy-mcp`)

English | **[繁體中文](README.zh-TW.md)**

[![CI](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Turn **Google Antigravity CLI (`agy`)** into a standard local **MCP (Model Context Protocol) server** so you can orchestrate Antigravity directly from **Codex CLI**, **Claude Code**, **Cursor**, **VS Code Copilot**, **Windsurf**, **Cline / Roo Code**, or **Claude Desktop** — complete with live progress streaming, multi-turn conversation resume, real Git diff verification, background parallel jobs, and strict workspace guardrails.

> For deep-dive architecture, full tool schemas, security model, and troubleshooting, see the **[Project Wiki](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki)**.

![Architecture Overview](docs/assets/architecture-overview.png)

---

## Why Use It?

- **Multi-agent collaboration**: Let your primary agent (Codex, Claude, Cursor) own architecture and diff review while delegating implementation, tests, or read-only second opinions to Antigravity.
- **Live progress streaming (`stream-json`)**: Emits real-time MCP progress notifications during synchronous runs and live step history inside `agy_job_status` for background jobs — no more staring at a silent spinner.
- **True multi-turn follow-ups**: Every run returns a `conversation_id`; use `agy_resume` to request targeted fixes without repeating context.
- **Ground-truth `changed_files`**: Captures before/after `git status` + file fingerprints so the caller always sees what Antigravity actually changed on disk.
- **Safety guardrails by default**: Workspace allowlist (`AGY_ALLOWED_ROOTS`), `--sandbox` enforced by default, zero-shell `argv` execution, automatic temp-file handling for long prompts, and process-tree cleanup on timeout.

---

## Quick Start (3 Steps)

### 1. Install

Prerequisites: Python 3.11+, [uv](https://docs.astral.sh/uv/), and an authenticated Antigravity CLI (`agy`).

```bash
git clone https://github.com/ijustwanthighergrade/antigravity-mcp-bridge.git
cd antigravity-mcp-bridge
uv sync
```

Verify your environment with the built-in diagnostic command:

```bash
uv run agy-mcp doctor
```

![Quick Start: agy-mcp doctor and setup](docs/assets/quickstart-setup-doctor.png)

### 2. Connect Your MCP Client (1 Command)

Use the built-in `setup` helper to auto-detect your `.venv` Python and `agy` binary paths and generate (or write) the exact config for your client:

```bash
# Preview config snippet (replace <PATH_TO_YOUR_PROJECTS> with your workspace root)
uv run agy-mcp setup --client codex --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client claude --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client cursor --roots "<PATH_TO_YOUR_PROJECTS>"
uv run agy-mcp setup --client vscode --roots "<PATH_TO_YOUR_PROJECTS>"
```

To write the config file directly (safely merging with existing configs without overwriting unrelated entries):

```bash
# Codex CLI: write into ~/.codex/config.toml AND install the delegation skill
uv run agy-mcp setup --client codex --roots "<PATH_TO_YOUR_PROJECTS>" --write --install-skill

# Project-scoped MCP configs (writes .mcp.json / .cursor/mcp.json / .vscode/mcp.json)
uv run agy-mcp setup --client claude --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
uv run agy-mcp setup --client cursor --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
uv run agy-mcp setup --client vscode --roots "<PATH_TO_YOUR_PROJECTS>" --target-dir "<PROJECT_DIR>" --write
```

Prefer manual setup? Ready-to-copy templates are in [`examples/`](examples/):
- [`examples/codex-config.toml`](examples/codex-config.toml) + [`examples/codex-skill-agy-delegation.md`](examples/codex-skill-agy-delegation.md)
- [`examples/mcp-servers.json`](examples/mcp-servers.json) (Claude Code, Cursor, Windsurf, Cline, Roo Code, Claude Desktop)
- [`examples/vscode-mcp.json`](examples/vscode-mcp.json) (VS Code Copilot)

### 3. Restart Your Client & Try Your First Prompt

> "Call `agy_info` to confirm the Antigravity MCP bridge is healthy and show available models."

---

## Everyday Usage Examples

![Multi-Turn Collaboration Loop](docs/assets/workflow-loop-demo.png)

Just talk naturally to Codex, Claude Code, Cursor, or VS Code Copilot:

### Read-only second opinion / Code review (never edits files)
> "Use `agy_review` to inspect `src/auth.py` for race conditions and security issues without modifying any files."

### Delegate implementation -> inspect diff -> request fixes
> "Use `agy_run` to have Antigravity implement pagination for `/items` with unit tests. Then inspect `changed_files` and `git diff`; if anything is missing, use `agy_resume` to ask it to fix the gaps."

### Long-running or parallel git worktree tasks
> "Launch two background tasks with `agy_start_job` in `../wt-api` and `../wt-ui`. Let's keep discussing the docs while they run, and check live progress with `agy_job_status`."

### Machine-readable structured findings (`json_schema`)
> "Call `agy_review` across `src/` with `json_schema` requiring `{findings: [{file, line, severity, suggestion}]}`."

---

## MCP Tools Cheat Sheet

| Tool | Purpose | Default Safety |
| :--- | :--- | :--- |
| **`agy_review`** | Read-only code review, planning, or research | Read-only headless permissions + `--sandbox` |
| **`agy_run`** | Implement code, refactor, and run tests | `--mode auto` + `--sandbox` (or `accept-edits`) |
| **`agy_resume`** | Follow up on a prior `conversation_id` | Resumes existing session (`auto` + `--sandbox`) |
| **`agy_start_job`** | Run long or parallel tasks asynchronously | Returns `job_id` immediately |
| **`agy_job_status`** | Poll live step progress & retrieve final result | Read-only (omit `job_id` to list recent jobs) |
| **`agy_cancel_job`** | Cancel a running job & kill its process tree | Background jobs only |
| **`agy_info`** | Inspect server version, policy & available models | Read-only |

---

## Configuration Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `AGY_ALLOWED_ROOTS` | Unrestricted (recommended to set) | Allowed workspace roots separated by OS path separator (`;` on Windows, `:` on macOS/Linux) |
| `AGY_ALLOW_UNSANDBOXED` | `false` | Whether callers may pass `sandbox=false` |
| `AGY_BIN` | Auto-detected from `PATH` | Explicit path to `agy` / `agy.exe` (optional) |
| `AGY_DEFAULT_MODEL` / `AGY_DEFAULT_EFFORT` | Inherit `agy` defaults | Default model and reasoning effort (`none\|low\|medium\|high\|xhigh\|max`) |
| `AGY_DEFAULT_TIMEOUT_SEC` | `300` | Default sync timeout in seconds (capped by `AGY_MAX_TIMEOUT_SEC`, default `1800`) |
| `AGY_MAX_CONCURRENT_JOBS` | `4` | Max concurrent background jobs |
| `AGY_LOG_DIR` | `<repo>/logs` (or `~/.agy-mcp/logs`) | Directory for `calls.jsonl` audit log (`off` to disable) |

---

## Documentation (Wiki)

- **[Wiki Home](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki)**
- **[Architecture & How It Works](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Architecture-and-How-It-Works)**
- **[Tools Reference](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Tools-Reference)**
- **[Security & Policy Model](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Security-and-Policy-Model)**
- **[Multi-Client Setup & Troubleshooting](https://github.com/ijustwanthighergrade/antigravity-mcp-bridge/wiki/Multi-Client-Setup-and-Troubleshooting)**

---

## Development & Testing

```bash
# Run unit & MCP stdio protocol tests
uv run pytest -v

# Run live integration tests against real agy CLI (requires logged-in agy)
AGY_RUN_LIVE_TESTS=1 uv run pytest tests/test_live_integration.py -v
```

## License

Released under the [MIT License](LICENSE).
