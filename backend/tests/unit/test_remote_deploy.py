# SPDX-License-Identifier: AGPL-3.0-or-later
"""``deploy/remote-deploy.sh``: the server side of a deploy (roadmap S17, docs/ops/deploy.md).

The deploy job of ``.github/workflows/deploy.yml`` runs it over ssh, as the forced command of
its key. Here the clone of the server and its origin are real git repositories in a temporary
folder, with three releases; ``docker`` and ``curl`` are stubs that record their calls.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from tests.unit.test_deploy_files import ROOT

SCRIPT = ROOT / "deploy" / "remote-deploy.sh"
TOKEN = "token-of-the-test-run"
COMPOSE = "compose --file docker-compose.prod.yml"
GIT = shutil.which("git")
SH = shutil.which("sh") or "/bin/sh"
STUB_DOCKER = """#!/bin/sh
printf 'docker %s | %s\\n' "$*" "${PAROLES_VERSION:-}" >>"$CALLS"
case "$1" in login) cat >>"$CALLS.stdin" ;; esac
for failing in $DOCKER_FAILS; do
	case "$*" in *"$(echo "$failing" | tr _ ' ')"*) exit 1 ;; esac
done
"""
STUB_CURL = """#!/bin/sh
printf 'curl %s\\n' "$*" >>"$CALLS"
[ -z "$CURL_FAILS" ]
"""

pytestmark = pytest.mark.skipif(GIT is None, reason="needs git")


def git(folder: Path, *args: str) -> str:
    assert GIT is not None
    done = subprocess.run(  # noqa: S603 (fixed arguments)
        [GIT, "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull, "HOME": str(folder)},
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _release(origin: Path, tag: str, files: dict[str, str]) -> None:
    for name, content in files.items():
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text(content, encoding="utf-8")
    git(origin, "add", "--all")
    git(origin, "commit", "--quiet", "--message", tag)
    git(origin, "tag", tag)


@dataclass(frozen=True)
class Server:
    clone: Path
    calls: Path
    stubs: Path

    def env(self) -> str:
        return (self.clone / ".env").read_text(encoding="utf-8")

    def head(self) -> str:
        return git(self.clone, "describe", "--tags", "--exact-match")

    def deploy(
        self, command: str, *, docker_fails: str = "", curl_fails: bool = False
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        done = subprocess.run(  # noqa: S603 (the script under test, from the clone)
            [SH, str(self.clone / "deploy" / "remote-deploy.sh")],
            input=f"{TOKEN}\n",
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{self.stubs}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.clone.parent),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "SSH_ORIGINAL_COMMAND": command,
                "CALLS": str(self.calls),
                "DOCKER_FAILS": docker_fails,
                "CURL_FAILS": "yes" if curl_fails else "",
                "DEPLOY_HEALTH_TRIES": "2",
                "DEPLOY_HEALTH_DELAY": "0",
            },
        )
        calls = self.calls.read_text(encoding="utf-8").splitlines() if self.calls.exists() else []
        return done, calls


@pytest.fixture
def server(tmp_path: Path) -> Server:
    """A server that runs v0.1.0; its origin also has v0.1.1 (no migration) and v0.2.0 (one)."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "--quiet")
    script = SCRIPT.read_text(encoding="utf-8")
    _release(origin, "v0.1.0", {
        ".gitignore": ".env\n",
        "docker-compose.prod.yml": "services: {}\n",
        "deploy/remote-deploy.sh": script,
        "backend/migrations/versions/0001_first.py": "revision = '0001'\n",
    })  # fmt: skip
    _release(origin, "v0.1.1", {"README.md": "A fix without a migration.\n"})
    _release(origin, "v0.2.0", {"backend/migrations/versions/0002_more.py": "revision = '0002'\n"})
    clone = tmp_path / "paroles"
    git(tmp_path, "clone", "--quiet", str(origin), str(clone))
    git(clone, "checkout", "--quiet", "--detach", "v0.1.0")
    (clone / ".env").write_text(
        "PAROLES_VERSION=v0.1.0\nSITE_DOMAIN=staging.example.org\n"
        "STAGING_PASSWORD_HASH='$2a$14$kept.as.it.is'\n",
        encoding="utf-8",
    )
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, stub in (("docker", STUB_DOCKER), ("curl", STUB_CURL)):
        (stubs / name).write_text(stub, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return Server(clone, tmp_path / "calls", stubs)


def test_a_deploy_syncs_the_files_pulls_migrates_starts_and_records_the_version(
    server: Server,
) -> None:
    done, calls = server.deploy("deploy v0.1.1 geriogerg")

    assert done.returncode == 0, done.stderr
    assert calls == [
        "docker login ghcr.io --username geriogerg --password-stdin | v0.1.1",
        f"docker {COMPOSE} pull api | v0.1.1",
        f"docker {COMPOSE} build web backup | v0.1.1",
        "docker logout ghcr.io | v0.1.1",
        f"docker {COMPOSE} up --detach --wait --wait-timeout 600 | v0.1.1",
        "curl --fail --silent --show-error --max-time 10 --resolve "
        "staging.example.org:443:127.0.0.1 https://staging.example.org/healthz",
    ]
    # The token reaches the login on its standard input, never a command line.
    assert (server.calls.parent / "calls.stdin").read_text(encoding="utf-8") == f"{TOKEN}\n"
    assert server.head() == "v0.1.1"
    assert server.env() == (
        "PAROLES_VERSION=v0.1.1\nSITE_DOMAIN=staging.example.org\n"
        "STAGING_PASSWORD_HASH='$2a$14$kept.as.it.is'\n"
    )


def test_a_deploy_that_changes_the_schema_backs_up_first(server: Server) -> None:
    done, calls = server.deploy("deploy v0.2.0 geriogerg")

    assert done.returncode == 0, done.stderr
    backup = calls.index(f"docker {COMPOSE} run --rm -T backup | v0.2.0")
    assert backup < calls.index(f"docker {COMPOSE} up --detach --wait --wait-timeout 600 | v0.2.0")


def test_a_failed_backup_before_a_migration_changes_nothing(server: Server) -> None:
    done, calls = server.deploy("deploy v0.2.0 geriogerg", docker_fails="run_--rm_-T_backup")

    assert done.returncode == 1
    assert "backup" in done.stderr
    assert not [call for call in calls if " up " in call]
    assert server.head() == "v0.1.0"
    assert server.env().startswith("PAROLES_VERSION=v0.1.0\n")


def test_a_failed_health_check_without_migration_brings_back_the_previous_version(
    server: Server,
) -> None:
    done, calls = server.deploy("deploy v0.1.1 geriogerg", curl_fails=True)

    assert done.returncode == 1
    starts = [call for call in calls if " up " in call]
    assert [start.rsplit(" | ", 1)[1] for start in starts] == ["v0.1.1", "v0.1.0"]
    assert server.head() == "v0.1.0"
    assert server.env().startswith("PAROLES_VERSION=v0.1.0\n")
    assert "bringing back v0.1.0" in done.stderr


def test_a_failed_health_check_after_a_migration_does_not_start_the_old_code(
    server: Server,
) -> None:
    done, calls = server.deploy("deploy v0.2.0 geriogerg", curl_fails=True)

    assert done.returncode == 1
    starts = [call for call in calls if " up " in call]
    assert [start.rsplit(" | ", 1)[1] for start in starts] == ["v0.2.0"]
    assert "docs/ops/restore.md" in done.stderr


# The first deploy: .env still holds the line of deploy/env.example, so no release ran before.
# There is nothing to back up and nothing to bring back; a second try starts from the first.
def test_the_first_deploy_needs_no_previous_release(server: Server) -> None:
    template = (ROOT / "deploy" / "env.example").read_text(encoding="utf-8")
    [line] = [line for line in template.splitlines() if line.startswith("PAROLES_VERSION=")]
    (server.clone / ".env").write_text(
        server.env().replace("PAROLES_VERSION=v0.1.0", line), encoding="utf-8"
    )

    failed, failed_calls = server.deploy("deploy v0.2.0 geriogerg", curl_fails=True)
    done, calls = server.deploy("deploy v0.2.0 geriogerg")

    assert failed.returncode == 1
    assert "no release ran before it" in failed.stderr
    assert not [call for call in failed_calls if "backup" in call and " run " in call]
    assert done.returncode == 0, done.stderr
    assert [call for call in calls[len(failed_calls) :] if " up " in call] == [
        f"docker {COMPOSE} up --detach --wait --wait-timeout 600 | v0.2.0"
    ]
    assert server.head() == "v0.2.0"
    assert server.env().startswith("PAROLES_VERSION=v0.2.0\n")


@pytest.mark.parametrize(
    "command",
    [
        "deploy latest geriogerg",
        "deploy v1.2 geriogerg",
        "deploy v1.2.3-rc1 geriogerg",
        "deploy v1.2.3;reboot geriogerg",
        "deploy v1.2.3 gerio$(reboot)",
        "deploy v1.2.3",
        "shell v1.2.3 geriogerg",
        "deploy v1.2.3 geriogerg extra",
        "deploy * geriogerg",
    ],
)
def test_the_deploy_refuses_a_version_that_is_not_a_release_tag(
    server: Server, command: str
) -> None:
    done, calls = server.deploy(command)

    assert done.returncode == 2
    assert calls == []
    assert server.head() == "v0.1.0"
    assert server.env().startswith("PAROLES_VERSION=v0.1.0\n")
