# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily job of the server, ``deploy/daily.sh`` (roadmap S17, docs/ops/deploy.md).

A stub ``docker`` records the commands the job runs, and fails those it is told to.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
from tests.unit.test_backup_scripts import SHELLS
from tests.unit.test_deploy_files import ROOT

from paroles.cli.ops import DailyStep

DAILY = ROOT / "deploy" / "daily.sh"
COMPOSE = "compose --file docker-compose.prod.yml run --rm -T"
STUB = """#!/bin/sh
printf '%s | %s\\n' "$(pwd)" "$*" >>"$DOCKER_CALLS"
for failing in $DOCKER_FAILS; do
	case "$*" in *" $(echo "$failing" | tr _ ' ')") exit 1 ;; esac
done
"""


def run_daily(
    tmp_path: Path, shell: str, *failing: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the job; each of ``failing`` (spaces written ``_``) fails the commands it ends."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "docker").write_text(STUB, encoding="utf-8")
    (stubs / "docker").chmod(0o755)
    calls = tmp_path / "calls"
    done = subprocess.run(  # noqa: S603 (the script under test)
        [shell, str(DAILY)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "DOCKER_CALLS": str(calls),
            "DOCKER_FAILS": " ".join(failing),
        },
    )
    lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    for line in lines:
        assert line.startswith(f"{ROOT} | "), "runs from the clone of the repository"
    return done, [line.split(" | ", 1)[1] for line in lines]


# The purge first, so that a backup holds nothing the retention periods no longer allow.
@pytest.mark.parametrize("shell", SHELLS)
def test_the_daily_job_purges_acknowledges_tells_backs_up_then_checks_the_budget(
    tmp_path: Path, shell: str
) -> None:
    done, calls = run_daily(tmp_path, shell)

    assert done.returncode == 0, done.stderr
    assert calls == [
        f"{COMPOSE} ops paroles ops purge",
        f"{COMPOSE} ops paroles moderation acknowledge-pending",
        f"{COMPOSE} ops paroles moderation notify-pending",
        f"{COMPOSE} backup",
        f"{COMPOSE} ops paroles ops budget-alert",
    ]


@pytest.mark.parametrize("shell", SHELLS)
def test_a_failed_step_does_not_stop_the_others_and_warns_the_operator(
    tmp_path: Path, shell: str
) -> None:
    # The backup fails, and so does the mail that tells it: the job goes on all the same.
    done, calls = run_daily(tmp_path, shell, "ops_purge", "-T_backup", "job-failed_backup")

    assert done.returncode == 1
    assert calls == [
        f"{COMPOSE} ops paroles ops purge",
        f"{COMPOSE} ops paroles ops job-failed purge",
        f"{COMPOSE} ops paroles moderation acknowledge-pending",
        f"{COMPOSE} ops paroles moderation notify-pending",
        f"{COMPOSE} backup",
        f"{COMPOSE} ops paroles ops job-failed backup",
        f"{COMPOSE} ops paroles ops budget-alert",
    ]
    assert "purge failed" in done.stderr
    assert "backup failed" in done.stderr
    assert "could not be warned" in done.stderr


# The name a step gives `paroles ops job-failed` is one it accepts: else the warning fails too.
def test_every_step_of_the_daily_job_is_one_job_failed_knows() -> None:
    script = DAILY.read_text(encoding="utf-8")

    steps = re.findall(r"^step (\S+) ", script, re.M)
    assert steps == [step.value for step in DailyStep]
