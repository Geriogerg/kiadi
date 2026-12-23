# SPDX-License-Identifier: AGPL-3.0-or-later
"""The DCO check of pull requests (S37b, CONTRIBUTING.md, ADR-0038): every commit a pull request
brings is signed off by its author (``git commit -s``). Fictional contributors only."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from tests.unit.test_deploy_files import ROOT

SCRIPT = ROOT / "scripts" / "check-dco.sh"
GIT = shutil.which("git")
AUTHOR = ("Contributrice Exemple", "contributrice@example.org")
OTHER = ("Autre Exemple", "autre@example.org")

pytestmark = pytest.mark.skipif(GIT is None, reason="needs git")


class Repository:
    """A throwaway repository, apart from the git configuration of the machine."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(folder),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "--quiet", "--initial-branch=main")
        self.base = self.commit("Base", "base commit")

    def git(self, *args: str, who: tuple[str, str] = AUTHOR) -> str:
        assert GIT is not None
        name, email = who
        env = self.env | {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
        }
        done = subprocess.run(  # noqa: S603 (fixed arguments)
            [GIT, *args], cwd=self.folder, env=env, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    def commit(self, subject: str, *trailers: str, who: tuple[str, str] = AUTHOR) -> str:
        (self.folder / f"{subject}.txt").write_text(subject, encoding="utf-8")
        self.git("add", ".", who=who)
        message = subject + ("\n\n" + "\n".join(trailers) if trailers else "")
        self.git("commit", "--quiet", "--no-gpg-sign", "-m", message, who=who)
        return self.git("rev-parse", "HEAD")

    def check(self) -> subprocess.CompletedProcess[str]:
        head = self.git("rev-parse", "HEAD")
        return subprocess.run(  # noqa: S603 (fixed arguments)
            ["/bin/sh", str(SCRIPT), self.base, head],
            cwd=self.folder,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )


def signed(who: tuple[str, str]) -> str:
    return f"Signed-off-by: {who[0]} <{who[1]}>"


def test_commits_signed_off_by_their_author_pass(tmp_path: Path) -> None:
    repository = Repository(tmp_path)
    repository.commit("feat(adapters): first", signed(AUTHOR))
    repository.commit("test(adapters): second", signed(AUTHOR))

    result = repository.check()

    assert result.returncode == 0, result.stderr
    assert "2 commits signed off by their authors" in result.stdout


def test_a_commit_without_a_sign_off_is_named(tmp_path: Path) -> None:
    repository = Repository(tmp_path)
    repository.commit("feat(adapters): signed", signed(AUTHOR))
    unsigned = repository.commit("fix(adapters): unsigned")

    result = repository.check()

    assert result.returncode == 1
    assert f"{unsigned[:12]} fix(adapters): unsigned" in result.stderr
    assert "feat(adapters): signed" not in result.stderr
    assert "git commit -s" in result.stderr
    # The contributor's address is public in the commit, but never repeated in the log.
    assert AUTHOR[1] not in result.stderr


def test_a_sign_off_by_someone_else_is_refused(tmp_path: Path) -> None:
    repository = Repository(tmp_path)
    other = repository.commit("feat(adapters): signed by another", signed(OTHER))

    result = repository.check()

    assert result.returncode == 1
    assert f"{other[:12]} feat(adapters): signed by another" in result.stderr


def test_a_merge_commit_needs_no_sign_off(tmp_path: Path) -> None:
    repository = Repository(tmp_path)
    repository.git("checkout", "--quiet", "-b", "side")
    repository.commit("feat(adapters): on a side branch", signed(AUTHOR))
    repository.git("checkout", "--quiet", "main")
    repository.commit("feat(adapters): on main", signed(AUTHOR))
    repository.git("merge", "--quiet", "--no-ff", "--no-gpg-sign", "-m", "Merge side", "side")

    result = repository.check()

    assert result.returncode == 0, result.stderr
    assert "2 commits signed off by their authors" in result.stdout


def test_the_ci_checks_the_sign_offs_of_pull_requests_only() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    job = workflow["jobs"]["dco"]

    assert job["if"] == "github.event_name == 'pull_request'"
    checkout = job["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0  # the commits of the pull request
    run = job["steps"][1]
    assert run["run"] == 'sh scripts/check-dco.sh "$BASE" "$HEAD"'
    assert run["env"] == {
        "BASE": "${{ github.event.pull_request.base.sha }}",
        "HEAD": "${{ github.event.pull_request.head.sha }}",
    }
