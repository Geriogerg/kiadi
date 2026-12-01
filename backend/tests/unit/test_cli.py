# SPDX-License-Identifier: AGPL-3.0-or-later
from importlib.metadata import version

from typer.testing import CliRunner

from paroles.cli.main import app


def test_version_command_prints_package_version() -> None:
    result = CliRunner().invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == version("paroles")


def test_worker_placeholder_logs_alive(monkeypatch) -> None:
    monkeypatch.setenv(
        "PAROLES_DATABASE_URL", "postgresql+psycopg://user:unused@localhost:1/unused"
    )

    result = CliRunner().invoke(app, ["worker-placeholder", "--interval", "0", "--max-ticks", "2"])

    assert result.exit_code == 0
    assert result.stdout.count("worker alive") == 2
