# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pre-commit hook that keeps locked test splits as they are (roadmap S08)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check-locked-splits.sh"
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(GIT is None, reason="needs git")


def git(repo: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.org",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.org",
    }
    subprocess.run([str(GIT), *args], cwd=repo, env=env, check=True, capture_output=True)  # noqa: S603 (fixed arguments, test repository)


def hook(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (the script under test)
        ["/bin/sh", str(SCRIPT)], cwd=repo, capture_output=True, text=True, check=False
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    locked = tmp_path / "evals" / "datasets" / "v1"
    locked.mkdir(parents=True)
    (locked / "test.jsonl").write_text('{"a":1}\n', encoding="utf-8")
    (locked / "LOCK.json").write_text('{"sha256":"x"}\n', encoding="utf-8")
    (locked / "dev.jsonl").write_text('{"a":2}\n', encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "lock v1")
    return tmp_path


# 19
def test_hook_blocks_modified_test_split_allows_new_version(repo: Path) -> None:
    v1 = repo / "evals" / "datasets" / "v1"
    assert hook(repo).returncode == 0  # nothing staged

    (v1 / "dev.jsonl").write_text('{"a":3}\n', encoding="utf-8")  # dev may change
    v2 = repo / "evals" / "datasets" / "v2"
    v2.mkdir()
    (v2 / "test.jsonl").write_text('{"b":1}\n', encoding="utf-8")  # a new version
    (v2 / "LOCK.json").write_text('{"sha256":"y"}\n', encoding="utf-8")
    git(repo, "add", ".")
    assert hook(repo).returncode == 0

    (v1 / "test.jsonl").write_text('{"a":9}\n', encoding="utf-8")
    git(repo, "add", ".")
    changed = hook(repo)
    assert changed.returncode == 1
    assert "evals/datasets/v1/test.jsonl" in changed.stderr
    git(repo, "checkout", "HEAD", "--", "evals/datasets/v1/test.jsonl")

    git(repo, "rm", "-q", "evals/datasets/v1/LOCK.json")
    deleted = hook(repo)
    assert deleted.returncode == 1
    assert "evals/datasets/v1/LOCK.json" in deleted.stderr
    git(repo, "reset", "-q", "HEAD", "--", "evals/datasets/v1/LOCK.json")
    git(repo, "checkout", "--", "evals/datasets/v1/LOCK.json")

    git(repo, "mv", "evals/datasets/v1/test.jsonl", "evals/datasets/v1/test-old.jsonl")
    assert hook(repo).returncode == 1  # a rename removes the locked file
