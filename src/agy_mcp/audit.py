"""Append-only JSONL audit logging for agy-mcp tool calls (F4)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditLogger:
    """Writes one JSON line per invocation to <log_dir>/calls.jsonl."""

    def __init__(self, log_dir: Path | None) -> None:
        self.log_dir = log_dir

    @property
    def log_file(self) -> Path | None:
        if self.log_dir is None:
            return None
        return self.log_dir / "calls.jsonl"

    def record(
        self,
        *,
        tool: str,
        cwd: str,
        prompt: str,
        mode: str | None,
        model: str | None,
        effort: str | None,
        sandbox: bool | None,
        result: dict[str, Any],
        job_id: str | None = None,
    ) -> None:
        target = self.log_file
        if target is None:
            return

        preview = " ".join(prompt.split())[:120]
        error_text = result.get("error")
        if isinstance(error_text, str) and len(error_text) > 500:
            error_text = error_text[:500] + "..."

        changed_files = result.get("changed_files")
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "job_id": job_id,
            "cwd": cwd,
            "mode": mode,
            "model": model,
            "effort": effort,
            "sandbox": sandbox,
            "prompt_chars": len(prompt),
            "prompt_preview": preview,
            "ok": bool(result.get("ok")),
            "status": result.get("status"),
            "conversation_id": result.get("conversation_id"),
            "duration_seconds": result.get("duration_seconds"),
            "num_turns": result.get("num_turns"),
            "usage": result.get("usage"),
            "changed_files_count": len(changed_files) if isinstance(changed_files, list) else 0,
            "error": error_text,
        }

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[agy-mcp] Failed to write audit log: {exc}", file=sys.stderr)
