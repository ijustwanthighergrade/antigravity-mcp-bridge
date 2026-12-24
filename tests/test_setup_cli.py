"""Unit tests for `agy-mcp setup` and `agy-mcp doctor` CLI helpers."""

from __future__ import annotations

import json
from pathlib import Path

from agy_mcp.setup_cli import (
    build_cli_parser,
    install_codex_skill,
    run_doctor,
    run_setup,
)


def test_setup_writes_and_preserves_existing_codex_toml(tmp_path: Path, capsys) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text('model = "gpt-test"\n', encoding="utf-8")

    parser = build_cli_parser()
    args = parser.parse_args(
        [
            "setup",
            "--client",
            "codex",
            "--roots",
            str(tmp_path),
            "--write",
            "--config-path",
            str(cfg_path),
        ]
    )
    assert run_setup(args) == 0
    written = cfg_path.read_text(encoding="utf-8")
    assert 'model = "gpt-test"' in written
    assert "[mcp_servers.agy]" in written
    assert "[mcp_servers.agy.env]" in written
    assert "AGY_ALLOWED_ROOTS" in written

    # Second run without --force skips safely
    assert run_setup(args) == 0
    out = capsys.readouterr().out
    assert "Skipped:" in out

    # With --force replaces cleanly without duplicating
    args_force = parser.parse_args(
        [
            "setup",
            "--client",
            "codex",
            "--roots",
            str(tmp_path),
            "--timeout-sec",
            "450",
            "--write",
            "--force",
            "--config-path",
            str(cfg_path),
        ]
    )
    assert run_setup(args_force) == 0
    replaced = cfg_path.read_text(encoding="utf-8")
    assert replaced.count("[mcp_servers.agy]") == 1
    assert "AGY_DEFAULT_TIMEOUT_SEC = '450'" in replaced


def test_setup_merges_vscode_and_cursor_json(tmp_path: Path) -> None:
    parser = build_cli_parser()

    # Pre-existing .vscode/mcp.json with another server
    vscode_cfg = tmp_path / ".vscode" / "mcp.json"
    vscode_cfg.parent.mkdir(parents=True)
    vscode_cfg.write_text(json.dumps({"servers": {"other": {"type": "stdio", "command": "echo"}}}), encoding="utf-8")

    args_vs = parser.parse_args(
        ["setup", "--client", "vscode", "--roots", str(tmp_path), "--target-dir", str(tmp_path), "--write"]
    )
    assert run_setup(args_vs) == 0
    vs_data = json.loads(vscode_cfg.read_text(encoding="utf-8"))
    assert "other" in vs_data["servers"]
    assert vs_data["servers"]["agy"]["type"] == "stdio"

    # Cursor config
    args_cursor = parser.parse_args(
        ["setup", "--client", "cursor", "--roots", str(tmp_path), "--target-dir", str(tmp_path), "--write"]
    )
    assert run_setup(args_cursor) == 0
    cursor_data = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert "agy" in cursor_data["mcpServers"]
    assert cursor_data["mcpServers"]["agy"]["env"]["AGY_ALLOW_UNSANDBOXED"] == "false"


def test_setup_claude_preview_includes_cli_and_json(tmp_path: Path, capsys) -> None:
    parser = build_cli_parser()
    args = parser.parse_args(["setup", "--client", "claude", "--roots", str(tmp_path)])
    assert run_setup(args) == 0
    out = capsys.readouterr().out
    assert "claude mcp add agy" in out
    assert '"mcpServers"' in out


def test_install_codex_skill_and_doctor(tmp_path: Path, capsys) -> None:
    msg = install_codex_skill(home_dir=tmp_path)
    assert "Installed" in msg
    skill_file = tmp_path / ".codex" / "skills" / "agy-delegation" / "SKILL.md"
    assert skill_file.exists()
    assert "name: agy-delegation" in skill_file.read_text(encoding="utf-8")

    # Skip if already exists
    assert "Skipped:" in install_codex_skill(home_dir=tmp_path)

    parser = build_cli_parser()
    doc_args = parser.parse_args(["doctor", "--skip-models"])
    rc = run_doctor(doc_args)
    out = capsys.readouterr().out
    assert "agy-mcp version" in out
    assert rc in (0, 1)
