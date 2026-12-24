---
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
