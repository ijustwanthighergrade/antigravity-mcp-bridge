"""Unit tests for configuration and security policy guards (AC-1 / F2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agy_mcp.config import PolicyError, RUN_MODES, ServerConfig


def test_allowed_roots_accepts_subdirectories_and_rejects_traversal(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    nested = allowed / "repo_a"
    outside = tmp_path / "outside"
    nested.mkdir(parents=True)
    outside.mkdir(parents=True)

    cfg = ServerConfig.from_env({"AGY_ALLOWED_ROOTS": str(allowed)})
    assert cfg.validate_directory(str(nested)) == nested.resolve()

    with pytest.raises(PolicyError, match="outside AGY_ALLOWED_ROOTS"):
        cfg.validate_directory(str(outside))

    traversal = str(nested / ".." / ".." / "outside")
    with pytest.raises(PolicyError, match="outside AGY_ALLOWED_ROOTS"):
        cfg.validate_directory(traversal)


def test_missing_or_file_cwd_rejected(tmp_path: Path) -> None:
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("hi", encoding="utf-8")
    cfg = ServerConfig.from_env({})

    with pytest.raises(PolicyError, match="does not exist"):
        cfg.validate_directory(str(tmp_path / "missing"))

    with pytest.raises(PolicyError, match="not a directory"):
        cfg.validate_directory(str(file_path))


def test_sandbox_policy_blocks_unsandboxed_by_default() -> None:
    cfg_locked = ServerConfig.from_env({"AGY_ALLOW_UNSANDBOXED": "false"})
    assert cfg_locked.validate_sandbox(True) is True
    with pytest.raises(PolicyError, match="AGY_ALLOW_UNSANDBOXED=false"):
        cfg_locked.validate_sandbox(False)

    cfg_open = ServerConfig.from_env({"AGY_ALLOW_UNSANDBOXED": "true"})
    assert cfg_open.validate_sandbox(False) is False


def test_mode_effort_and_timeout_validation() -> None:
    cfg = ServerConfig.from_env(
        {
            "AGY_DEFAULT_EFFORT": "high",
            "AGY_DEFAULT_TIMEOUT_SEC": "120",
            "AGY_MAX_TIMEOUT_SEC": "600",
        }
    )
    assert cfg.validate_mode("auto", allowed=RUN_MODES) == "auto"
    assert cfg.validate_mode("accept-edits", allowed=RUN_MODES) == "accept-edits"
    with pytest.raises(PolicyError, match="Invalid mode"):
        cfg.validate_mode("plan", allowed=RUN_MODES)

    assert cfg.validate_effort(None) == "high"
    assert cfg.validate_effort("xhigh") == "xhigh"
    with pytest.raises(PolicyError, match="Invalid effort"):
        cfg.validate_effort("ultra")

    assert cfg.validate_timeout(None) == 120
    assert cfg.validate_timeout(300) == 300
    with pytest.raises(PolicyError, match="exceeds AGY_MAX_TIMEOUT_SEC"):
        cfg.validate_timeout(900)
    with pytest.raises(PolicyError, match="at least 1"):
        cfg.validate_timeout(0)
