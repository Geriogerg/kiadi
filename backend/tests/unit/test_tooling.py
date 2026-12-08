# SPDX-License-Identifier: AGPL-3.0-or-later
"""Repository tooling guards: Claude hooks, .env.example, .gitignore (roadmap R01)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = sorted((ROOT / ".claude" / "hooks").glob("*.sh"))
GIT = shutil.which("git")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    assert GIT is not None
    return subprocess.run(  # noqa: S603 (fixed arguments)
        [GIT, *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


@pytest.mark.skipif(GIT is None, reason="needs git")
def test_every_claude_hook_is_executable() -> None:
    assert HOOKS, "no hook script found"
    for hook in HOOKS:
        relative = hook.relative_to(ROOT).as_posix()
        mode = git("ls-files", "-s", "--", relative).stdout.split(" ", 1)[0]
        assert mode == "100755", f"{relative} has git mode {mode!r}"
        assert os.access(hook, os.X_OK), f"{relative} is not executable on disk"


def run_protect_hook(file_path: Path) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(file_path)}})
    return subprocess.run(  # noqa: S603 (the script under test, run as Claude Code runs it)
        [str(ROOT / ".claude" / "hooks" / "protect-files.sh")],
        input=payload,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("jq") is None, reason="the hooks need jq")
@pytest.mark.parametrize("name", [".env", ".env.local", "backend/.env"])
def test_protect_hook_blocks_secrets_files(name: str) -> None:
    result = run_protect_hook(ROOT / name)
    assert result.returncode == 2
    assert "Blocked" in result.stderr


@pytest.mark.skipif(shutil.which("jq") is None, reason="the hooks need jq")
def test_protect_hook_lets_env_example_through() -> None:
    assert run_protect_hook(ROOT / ".env.example").returncode == 0
