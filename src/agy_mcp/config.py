"""Configuration and security policy validation for agy-mcp."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

VALID_MODES = ("auto", "accept-edits", "readonly", "plan")
RUN_MODES = ("auto", "accept-edits")
VALID_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")


class PolicyError(ValueError):
    """Raised when a tool call violates configured security or input policies."""


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _parse_int(raw: str | None, default: int, minimum: int = 1) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        parsed = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, parsed)


def _discover_agy_bin(configured: str | None) -> str:
    if configured and configured.strip():
        return configured.strip()
    found = shutil.which("agy") or shutil.which("agy.exe")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidate = Path(local_app_data) / "agy" / "bin" / "agy.exe"
        if candidate.exists():
            return str(candidate)
    posix_candidate = Path.home() / ".local" / "bin" / "agy"
    if posix_candidate.exists():
        return str(posix_candidate)
    return "agy"


def _parse_allowed_roots(raw: str | None) -> tuple[Path, ...]:
    if not raw or raw.strip() in ("", "*"):
        return ()
    roots: list[Path] = []
    for part in raw.split(os.pathsep):
        cleaned = part.strip()
        if cleaned:
            roots.append(Path(cleaned).expanduser().resolve())
    return tuple(roots)


def _default_log_dir() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    if (repo_root / "pyproject.toml").exists():
        return repo_root / "logs"
    return Path.home() / ".agy-mcp" / "logs"


def _parse_log_dir(raw: str | None) -> Path | None:
    if raw is None or raw.strip() == "":
        return _default_log_dir()
    cleaned = raw.strip()
    if cleaned.lower() in ("off", "none", "false", "0"):
        return None
    return Path(cleaned).expanduser().resolve()


def _is_within_root(target: Path, root: Path) -> bool:
    """Case-insensitive path containment check on Windows, case-sensitive on POSIX."""
    norm_target = os.path.normcase(str(target.resolve()))
    norm_root = os.path.normcase(str(root.resolve()))
    try:
        return os.path.commonpath([norm_target, norm_root]) == norm_root
    except ValueError:
        # Different drives on Windows (e.g., C:\ vs E:\)
        return False


@dataclass(frozen=True)
class ServerConfig:
    agy_bin: str
    allowed_roots: tuple[Path, ...]
    allow_unsandboxed: bool
    default_model: str | None
    default_effort: str | None
    default_timeout_sec: int
    max_timeout_sec: int
    max_concurrent_jobs: int
    long_prompt_threshold: int
    log_dir: Path | None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> ServerConfig:
        source = env if env is not None else os.environ
        default_model = (source.get("AGY_DEFAULT_MODEL") or "").strip() or None
        default_effort_raw = (source.get("AGY_DEFAULT_EFFORT") or "").strip().lower() or None
        if default_effort_raw and default_effort_raw not in VALID_EFFORTS:
            default_effort_raw = None

        max_timeout = _parse_int(source.get("AGY_MAX_TIMEOUT_SEC"), default=1800, minimum=10)
        default_timeout = min(
            _parse_int(source.get("AGY_DEFAULT_TIMEOUT_SEC"), default=300, minimum=5),
            max_timeout,
        )

        return cls(
            agy_bin=_discover_agy_bin(source.get("AGY_BIN")),
            allowed_roots=_parse_allowed_roots(source.get("AGY_ALLOWED_ROOTS")),
            allow_unsandboxed=_parse_bool(source.get("AGY_ALLOW_UNSANDBOXED"), default=False),
            default_model=default_model,
            default_effort=default_effort_raw,
            default_timeout_sec=default_timeout,
            max_timeout_sec=max_timeout,
            max_concurrent_jobs=_parse_int(source.get("AGY_MAX_CONCURRENT_JOBS"), default=4, minimum=1),
            long_prompt_threshold=_parse_int(
                source.get("AGY_LONG_PROMPT_THRESHOLD"), default=12000, minimum=1000
            ),
            log_dir=_parse_log_dir(source.get("AGY_LOG_DIR")),
        )

    def validate_directory(self, path_str: str, field_name: str = "cwd") -> Path:
        if not path_str or not path_str.strip():
            raise PolicyError(f"'{field_name}' is required and must be a non-empty directory path.")
        candidate = Path(path_str).expanduser()
        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:
            raise PolicyError(f"Invalid '{field_name}' path '{path_str}': {exc}") from exc

        if not resolved.exists():
            raise PolicyError(f"'{field_name}' does not exist: {resolved}")
        if not resolved.is_dir():
            raise PolicyError(f"'{field_name}' is not a directory: {resolved}")

        if self.allowed_roots and not any(_is_within_root(resolved, root) for root in self.allowed_roots):
            roots_display = os.pathsep.join(str(r) for r in self.allowed_roots)
            raise PolicyError(
                f"'{field_name}' ({resolved}) is outside AGY_ALLOWED_ROOTS ({roots_display})."
            )
        return resolved

    def validate_mode(self, mode: str | None, allowed: tuple[str, ...] = VALID_MODES, default: str = "auto") -> str:
        chosen = (mode or default).strip().lower()
        if chosen not in allowed:
            raise PolicyError(f"Invalid mode '{chosen}'. Allowed modes for this tool: {', '.join(allowed)}.")
        return chosen

    def validate_effort(self, effort: str | None) -> str | None:
        chosen = (effort if effort is not None else self.default_effort)
        if chosen is None or chosen.strip() == "":
            return None
        normalized = chosen.strip().lower()
        if normalized not in VALID_EFFORTS:
            raise PolicyError(f"Invalid effort '{normalized}'. Allowed values: {', '.join(VALID_EFFORTS)}.")
        return normalized

    def validate_model(self, model: str | None) -> str | None:
        chosen = model if model is not None else self.default_model
        if chosen is None or chosen.strip() == "":
            return None
        return chosen.strip()

    def validate_sandbox(self, sandbox: bool) -> bool:
        if not sandbox and not self.allow_unsandboxed:
            raise PolicyError(
                "Unsandboxed execution (sandbox=False) is blocked by AGY_ALLOW_UNSANDBOXED=false."
            )
        return sandbox

    def validate_timeout(self, timeout_sec: int | None, default_override: int | None = None) -> int:
        if timeout_sec is None:
            chosen = default_override if default_override is not None else self.default_timeout_sec
            return min(chosen, self.max_timeout_sec)
        if timeout_sec < 1:
            raise PolicyError("timeout_sec must be at least 1 second.")
        if timeout_sec > self.max_timeout_sec:
            raise PolicyError(
                f"timeout_sec ({timeout_sec}) exceeds AGY_MAX_TIMEOUT_SEC ({self.max_timeout_sec})."
            )
        return timeout_sec

    def validate_prompt(self, prompt: str) -> str:
        if not prompt or not prompt.strip():
            raise PolicyError("'prompt' must be a non-empty string.")
        return prompt

    def to_public_dict(self) -> dict[str, object]:
        return {
            "agy_bin": self.agy_bin,
            "agy_bin_exists": Path(self.agy_bin).exists() or shutil.which(self.agy_bin) is not None,
            "allowed_roots": [str(r) for r in self.allowed_roots],
            "allow_unsandboxed": self.allow_unsandboxed,
            "default_model": self.default_model,
            "default_effort": self.default_effort,
            "default_timeout_sec": self.default_timeout_sec,
            "max_timeout_sec": self.max_timeout_sec,
            "max_concurrent_jobs": self.max_concurrent_jobs,
            "long_prompt_threshold": self.long_prompt_threshold,
            "log_dir": str(self.log_dir) if self.log_dir else None,
        }
