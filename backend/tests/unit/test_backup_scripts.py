# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backup script of the server, run with the shells of the server and of the CI (S17).

``deploy/backup/backup.sh plan`` reads the names of the backups on its standard input and
prints those to delete: the newest backup of each of the 7 most recent days that have one, and
the newest of each of the 4 most recent weeks (Monday to Sunday, UTC) that have one, are kept.
The backups themselves (pg_dump, age, rclone) are tested in
``tests/integration/test_backup_restore.py``.
"""

import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.unit.test_deploy_files import ROOT

BACKUP = ROOT / "deploy" / "backup" / "backup.sh"
SHELLS = [shell for shell in ("sh", "dash") if shutil.which(shell)]
FORMAT = "paroles-%Y%m%dT%H%M%SZ.dump.age"


def _name(moment: datetime) -> str:
    return moment.strftime(FORMAT)


def plan(names: list[str], shell: str = "sh") -> list[str]:
    """The names ``backup.sh plan`` would delete."""
    result = subprocess.run(  # noqa: S603 (the script under test)
        [shell, str(BACKUP), "plan"],
        input="".join(f"{name}\n" for name in names),
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"]},
    )
    assert result.returncode == 0, result.stderr
    return sorted(result.stdout.splitlines())


def reference(names: list[str]) -> list[str]:
    """The rule, written independently of the script: ISO weeks from the standard library."""
    backups = sorted((_parse(name) for name in names if _is_backup(name)), reverse=True)
    kept: set[datetime] = set()
    last_day = last_week = None
    days = weeks = 0
    for moment in backups:
        day, week = moment.date(), moment.isocalendar()[:2]
        if day != last_day and days < 7:
            kept.add(moment)
            days, last_day = days + 1, day
        if week != last_week and weeks < 4:
            kept.add(moment)
            weeks, last_week = weeks + 1, week
    return sorted(_name(moment) for moment in backups if moment not in kept)


def _parse(name: str) -> datetime:
    return datetime.strptime(name, FORMAT).replace(tzinfo=UTC)


def _is_backup(name: str) -> bool:
    try:
        return _name(_parse(name)) == name
    except ValueError:
        return False


# Two backups a day for 40 days, at 02:15 and 14:15 UTC, up to Thursday 2026-12-10 14:15.
NOW = datetime(2026, 12, 10, 14, 15, tzinfo=UTC)
TWICE_A_DAY = [_name(NOW - timedelta(hours=12 * step)) for step in range(80)]


@pytest.mark.parametrize("shell", SHELLS)
def test_the_plan_keeps_the_newest_backup_of_each_of_the_last_7_days(shell: str) -> None:
    deleted = plan(TWICE_A_DAY, shell)

    for days_ago in range(7):
        day = NOW - timedelta(days=days_ago)
        assert _name(day) not in deleted, day
        assert _name(day - timedelta(hours=12)) in deleted, day


@pytest.mark.parametrize("shell", SHELLS)
def test_the_plan_keeps_the_newest_backup_of_each_of_the_last_4_weeks(shell: str) -> None:
    kept = sorted(set(TWICE_A_DAY) - set(plan(TWICE_A_DAY, shell)))

    # This week and the one before end within the 7 days; then the Sundays of the two weeks
    # before them. Nothing older.
    days = [datetime(2026, 12, day, 14, 15, tzinfo=UTC) for day in range(4, 11)]
    sundays = [datetime(2026, 11, day, 14, 15, tzinfo=UTC) for day in (22, 29)]
    assert kept == sorted(_name(moment) for moment in sundays + days)


@pytest.mark.parametrize("shell", SHELLS)
def test_the_plan_never_deletes_the_newest_backup(shell: str) -> None:
    assert plan([TWICE_A_DAY[0]], shell) == []
    # Backups stopped two months ago: the last ones stay, the plan counts backups, not days.
    stopped = [_name(NOW - timedelta(days=60 + step)) for step in range(20)]
    assert _name(NOW - timedelta(days=60)) not in plan(stopped, shell)
    assert len(plan(stopped, shell)) < len(stopped)


@pytest.mark.parametrize("shell", SHELLS)
def test_the_plan_never_deletes_a_file_it_did_not_name(shell: str) -> None:
    foreign = [
        "README",
        "paroles-20201010T021500Z.dump.age.partial",
        "paroles-20201010T021500Z.dump",
        "other-20201010T021500Z.dump.age",
        "paroles-2020101T021500Z.dump.age",
        "sub/paroles-20201010T021500Z.dump.age",
        "paroles-20201010T021500Z.dump.age ",
    ]

    assert plan(foreign + TWICE_A_DAY, shell) == plan(TWICE_A_DAY, shell)


# Leap days, year ends (ISO week 53, week 1 starting in December), months and days with a
# leading zero (08, 09: octal for the shell's arithmetic).
@pytest.mark.parametrize("shell", SHELLS)
@settings(max_examples=60, deadline=None)
@given(
    moments=st.lists(
        st.datetimes(
            # Hypothesis takes naive bounds and adds the time zone itself.
            min_value=datetime(2023, 12, 1),  # noqa: DTZ001
            max_value=datetime(2033, 1, 31),  # noqa: DTZ001
            timezones=st.just(UTC),
        ),
        min_size=1,
        max_size=40,
        unique_by=lambda moment: moment.replace(microsecond=0),
    )
)
def test_the_plan_matches_the_reference_rule(shell: str, moments: list[datetime]) -> None:
    names = [_name(moment) for moment in moments]

    assert plan(names, shell) == reference(names)


# The private key opens every backup: it never goes on the server (docs/ops/restore.md). Given
# by mistake in place of the public one, the backup stops before it reads the database, and the
# key is not written to the logs of the server.
@pytest.mark.parametrize("shell", SHELLS)
def test_a_backup_refuses_a_private_key_as_recipient_without_printing_it(shell: str) -> None:
    secret = "AGE-SECRET-KEY-1" + "QX7" * 19 + "Q"  # built here, so a secret scanner reads none
    result = subprocess.run(  # noqa: S603 (the script under test)
        [shell, str(BACKUP)],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": os.environ["PATH"],
            "BACKUP_AGE_RECIPIENT": secret,
            "BACKUP_REMOTE": "/nowhere",
            "PAROLES_APP_DATABASE_URL": "postgresql+psycopg://paroles_app:x@db:5432/paroles",
        },
    )

    assert result.returncode != 0
    assert "private key" in result.stderr
    assert "QX7QX7" not in result.stdout + result.stderr
