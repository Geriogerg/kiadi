# SPDX-License-Identifier: AGPL-3.0-or-later
"""``paroles ops job-failed NAME``: the daily job of the server warns the operator (S17).

Run by ``deploy/daily.sh`` when one of its steps fails, the database included: it needs none.
"""

from typing import Any

import pytest
from typer.testing import CliRunner

from paroles.cli import ops
from paroles.cli.main import app

OPERATOR = "operateur@example.org"


@pytest.fixture
def mailer(monkeypatch: pytest.MonkeyPatch, recording_mailer: Any) -> Any:
    """The mail of the commands, recorded; no database address at all."""
    built = recording_mailer()
    monkeypatch.setattr(ops, "build_mailer", lambda _settings: built)
    monkeypatch.delenv("PAROLES_DATABASE_URL", raising=False)
    monkeypatch.delenv("PAROLES_APP_DATABASE_URL", raising=False)
    monkeypatch.setenv("PAROLES_ALERT_EMAIL", OPERATOR)
    return built


@pytest.mark.parametrize(
    "job", ["purge", "acknowledge-pending", "notify-pending", "backup", "budget-alert"]
)
def test_job_failed_mails_the_operator_the_name_of_the_job_only(mailer: Any, job: str) -> None:
    done = CliRunner().invoke(app, ["ops", "job-failed", job])

    assert done.exit_code == 0, done.output
    [mail] = mailer.sent
    assert mail.to == OPERATOR
    assert job in mail.subject
    assert f"The step {job} of the daily job failed" in mail.body
    assert "journalctl" in mail.body
    assert OPERATOR not in done.output


def test_job_failed_names_only_the_steps_of_the_daily_job(mailer: Any) -> None:
    done = CliRunner().invoke(app, ["ops", "job-failed", "any text <script>"])

    assert done.exit_code == 2
    assert mailer.sent == []


def test_job_failed_stops_without_an_address_and_when_the_mail_does_not_leave(
    mailer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PAROLES_ALERT_EMAIL")
    unset = CliRunner().invoke(app, ["ops", "job-failed", "backup"])
    monkeypatch.setenv("PAROLES_ALERT_EMAIL", OPERATOR)
    ops.get_settings.cache_clear()
    mailer.failing = True
    refused = CliRunner().invoke(app, ["ops", "job-failed", "backup"])

    assert unset.exit_code == 1
    assert "PAROLES_ALERT_EMAIL" in unset.output
    assert refused.exit_code == 1
    assert "not sent" in refused.output
    assert OPERATOR not in refused.output
    assert mailer.sent == []
