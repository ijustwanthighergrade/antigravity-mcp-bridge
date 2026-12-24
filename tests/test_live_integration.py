"""Live integration tests against real agy.exe (AC-2).

Run explicitly with:
    $env:AGY_RUN_LIVE_TESTS = "1"
    pytest tests/test_live_integration.py -v
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from agy_mcp.config import ServerConfig
from agy_mcp.runner import AgyRequest, execute_agy, list_agy_models

pytestmark = pytest.mark.skipif(
    os.environ.get("AGY_RUN_LIVE_TESTS") != "1",
    reason="Set AGY_RUN_LIVE_TESTS=1 to run live integration tests against agy.exe.",
)


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "verify@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Verify"], cwd=repo, check=True)
    (repo / "README.md").write_text("# Live Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)


@pytest.mark.asyncio
async def test_live_models_info() -> None:
    cfg = ServerConfig.from_env({"AGY_LOG_DIR": "off"})
    res = await list_agy_models(cfg, timeout_sec=30)
    assert res["ok"] is True, f"agy models failed: {res}"
    assert len(res["output"]) > 0


@pytest.mark.asyncio
async def test_live_review_run_resume_and_long_prompt(tmp_path: Path) -> None:
    repo = tmp_path / "live_repo"
    repo.mkdir()
    _init_git_repo(repo)

    cfg = ServerConfig.from_env({"AGY_LOG_DIR": "off"})

    # 1) Read-only review (readonly mode)
    review = await execute_agy(
        cfg,
        AgyRequest(
            prompt="Read README.md and reply in one sentence with its title. Do not modify any files.",
            cwd=repo,
            mode="readonly",
            sandbox=True,
            timeout_sec=120,
        ),
    )
    assert review["ok"] is True, f"agy_review failed: {review}"
    assert review["conversation_id"]
    assert "Live Test Repo" in review["response"]
    git_after_review = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    assert git_after_review == ""

    # 2) Run (create a file) + check changed_files
    run_res = await execute_agy(
        cfg,
        AgyRequest(
            prompt="Create a file named hello.txt containing exactly the text 'hello from agy' and nothing else.",
            cwd=repo,
            mode="auto",
            sandbox=True,
            timeout_sec=180,
        ),
    )
    assert run_res["ok"] is True, f"agy_run failed: {run_res}"
    conv_id = run_res["conversation_id"]
    assert conv_id
    assert (repo / "hello.txt").exists()
    assert "hello from agy" in (repo / "hello.txt").read_text(encoding="utf-8")
    assert any("hello.txt" in item for item in run_res["changed_files"])

    # 3) Resume conversation to modify the same file
    resume_res = await execute_agy(
        cfg,
        AgyRequest(
            prompt="Append a second line 'resumed line' to the file you just created.",
            cwd=repo,
            mode="auto",
            sandbox=True,
            conversation_id=conv_id,
            timeout_sec=180,
        ),
    )
    assert resume_res["ok"] is True, f"agy_resume failed: {resume_res}"
    text = (repo / "hello.txt").read_text(encoding="utf-8")
    assert "resumed line" in text

    # 4) Long prompt (> 20KB) via temp file mechanism
    padding = ("# filler comment line for long prompt verification\n") * 450
    long_prompt = (
        f"{padding}\nFINAL INSTRUCTION: Reply with the exact token LONG_PROMPT_OK_9921 and nothing else."
    )
    assert len(long_prompt) > 20000
    long_res = await execute_agy(
        cfg,
        AgyRequest(
            prompt=long_prompt,
            cwd=repo,
            mode="readonly",
            sandbox=True,
            timeout_sec=120,
        ),
    )
    assert long_res["ok"] is True, f"long prompt failed: {long_res}"
    assert "LONG_PROMPT_OK_9921" in long_res["response"]
    assert not (repo / ".agy-mcp-tmp").exists()
