# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the LLM cost, read from the ledger of paid calls, and the warning at 80 % of the monthly
budget (roadmap S16, ADR-0028). No call is made: the ledger is filled by hand."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from typer.testing import CliRunner

from paroles.application.budget_alert import ALERT_SENT, AlertOnBudget
from paroles.cli import ops
from paroles.cli.main import app as cli
from paroles.domain.enums import LlmPurpose
from paroles.domain.errors import MailError
from paroles.domain.stance import LlmDayCost, month_span

pytestmark = pytest.mark.integration

OPERATOR = "exploitation@example.org"
MID_DECEMBER = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
MID_JANUARY = datetime(2027, 1, 15, 9, 0, tzinfo=UTC)


def paid(
    engine: Engine,
    at: str,
    euros: str,
    *,
    purpose: str = "stance",
    model: str = "mistral-small-2603",
    tokens: tuple[int, int] = (900, 40),
) -> None:
    """One paid call in the ledger, recorded ``at`` (a timestamp, or ``now``)."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO llm_usage (created_at, purpose, engine, engine_version,"
                " prompt_version, input_tokens, output_tokens, attempts, cost_eur, outcome)"
                " VALUES (CAST(:at AS timestamptz), :purpose, 'mistral', :model, 'test@1',"
                " :tokens_in, :tokens_out, 1, CAST(:euros AS numeric), 'ok')"
            ),
            {
                "at": at,
                "purpose": purpose,
                "model": model,
                "tokens_in": tokens[0],
                "tokens_out": tokens[1],
                "euros": euros,
            },
        )


def alerts(engine: Engine) -> list[dict[str, Any]]:
    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT details FROM audit_event WHERE action = :action ORDER BY created_at"),
            {"action": ALERT_SENT},
        )
        return [row[0] for row in rows]


# S16-D1
async def test_the_costs_of_a_month_are_summed_by_day_and_purpose(
    engine: Engine, uow_factory: Any
) -> None:
    paid(engine, "2026-11-30T23:59:59Z", "5")  # the month before
    paid(engine, "2026-12-01T00:00:00Z", "0.001")
    paid(engine, "2026-12-01T22:00:00Z", "0.002")
    paid(engine, "2026-12-01T12:00:00Z", "0.01", purpose="summary", tokens=(4000, 300))
    paid(engine, "2026-12-15T08:00:00Z", "0.004", model="mistral-small-2700")
    paid(engine, "2026-12-31T23:59:59Z", "0.0005")
    paid(engine, "2027-01-01T00:00:00Z", "7")  # the month after

    async with uow_factory() as uow:
        costs = await uow.llm_usage.by_day(*month_span("2026-12"))

    stance, summary = LlmPurpose.STANCE, LlmPurpose.SUMMARY
    assert costs == [
        LlmDayCost(date(2026, 12, 1), stance, "mistral-small-2603", 2, 1800, 80, 0.003),
        LlmDayCost(date(2026, 12, 1), summary, "mistral-small-2603", 1, 4000, 300, 0.01),
        LlmDayCost(date(2026, 12, 15), stance, "mistral-small-2700", 1, 900, 40, 0.004),
        LlmDayCost(date(2026, 12, 31), stance, "mistral-small-2603", 1, 900, 40, 0.0005),
    ]


# S16-D2
async def test_ops_costs_prints_the_month_its_total_and_its_share_of_the_budget(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    # A month that is over: the call paid now is of another month, whenever the test runs.
    commands_use_test_database.setenv("PAROLES_LLM_MONTHLY_BUDGET_EUR", "10")
    paid(engine, "2026-03-01T00:00:00Z", "0.5")
    paid(engine, "2026-03-01T22:00:00Z", "0.25")
    paid(engine, "2026-03-15T08:00:00Z", "1.25", purpose="summary", tokens=(4000, 300))
    paid(engine, "now", "0.125")

    march = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "costs", "--month=2026-03"])
    empty = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "costs", "--month", "2025-01"])
    current = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "costs"])
    refused = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "costs", "--month=2026-13"])

    assert march.exit_code == 0, march.output
    assert "LLM costs of 2026-03 (UTC days)" in march.output
    assert (
        "2026-03-01  stance   mistral-small-2603  2 calls  1800 tokens in  80 tokens out"
        "  0.7500 €" in march.output
    )
    assert (
        "2026-03-15  summary  mistral-small-2603  1 calls  4000 tokens in  300 tokens out"
        "  1.2500 €" in march.output
    )
    assert "Total: 2.0000 € in 3 calls, 20.0 % of the monthly budget (10.00 €)" in march.output
    assert empty.exit_code == 0, empty.output
    assert "No paid call in 2025-01" in empty.output
    assert current.exit_code == 0, current.output
    assert "Total: 0.1250 € in 1 calls, 1.2 % of the monthly budget (10.00 €)" in current.output
    assert refused.exit_code == 2, refused.output
    assert "YYYY-MM" in refused.output


def alert(uow_factory: Any, mailer: Any, *, now: datetime = MID_DECEMBER) -> AlertOnBudget:
    return AlertOnBudget(
        uow_factory, mailer, to=OPERATOR, monthly_budget_eur=10.0, clock=lambda: now
    )


# S16-D4: the acceptance criterion "a simulated LLM budget at 80 % triggers the alert".
async def test_a_budget_spent_at_80_percent_sends_one_alert(
    engine: Engine, uow_factory: Any, recording_mailer: Any
) -> None:
    mailer = recording_mailer()
    paid(engine, "2026-11-20T10:00:00Z", "9")  # last month's spending does not count
    paid(engine, "2026-12-02T10:00:00Z", "5")
    paid(engine, "2026-12-14T10:00:00Z", "3")

    outcome = await alert(uow_factory, mailer).run()

    assert (outcome.status, outcome.month) == ("sent", "2026-12")
    assert (outcome.spent_eur, outcome.budget_eur) == (pytest.approx(8.0), 10.0)
    [mail] = mailer.sent
    assert mail.to == OPERATOR
    assert "2026-12" in mail.subject
    assert "80 %" in mail.subject
    for said in ("8,00 €", "10,00 €", "80 %", "paroles ops costs --month 2026-12"):
        assert said in mail.body
    assert alerts(engine) == [{"month": "2026-12", "spent_eur": 8.0, "budget_eur": 10.0}]


# S16-D5
async def test_the_alert_is_sent_once_a_month(
    engine: Engine, uow_factory: Any, recording_mailer: Any
) -> None:
    mailer = recording_mailer()
    paid(engine, "2026-12-02T10:00:00Z", "8")
    await alert(uow_factory, mailer).run()

    paid(engine, "2026-12-14T10:00:00Z", "1.5")
    again = await alert(uow_factory, mailer).run()

    assert again.status == "already_sent"
    assert len(mailer.sent) == 1

    paid(engine, "2027-01-03T10:00:00Z", "9")
    next_month = await alert(uow_factory, mailer, now=MID_JANUARY).run()

    assert (next_month.status, next_month.month) == ("sent", "2027-01")
    assert len(mailer.sent) == 2
    assert [details["month"] for details in alerts(engine)] == ["2026-12", "2027-01"]


# S16-D6
async def test_under_80_percent_nothing_is_sent(
    engine: Engine, uow_factory: Any, recording_mailer: Any
) -> None:
    mailer = recording_mailer()
    paid(engine, "2026-12-02T10:00:00Z", "7.99")

    outcome = await alert(uow_factory, mailer).run()

    assert outcome.status == "under"
    assert outcome.spent_eur == pytest.approx(7.99)
    assert mailer.sent == []
    assert alerts(engine) == []


# S16-D7: an alert the mail server did not take is not recorded as sent: the next run sends it.
async def test_an_alert_that_could_not_leave_is_tried_again(
    engine: Engine, uow_factory: Any, recording_mailer: Any
) -> None:
    mailer = recording_mailer(failing=True)
    paid(engine, "2026-12-02T10:00:00Z", "8.5")

    with pytest.raises(MailError):
        await alert(uow_factory, mailer).run()
    assert alerts(engine) == []

    mailer.failing = False
    outcome = await alert(uow_factory, mailer).run()

    assert outcome.status == "sent"
    assert len(mailer.sent) == 1
    assert len(alerts(engine)) == 1


# S16-D4: the command the daily schedule runs.
async def test_ops_budget_alert_mails_the_operator_and_says_what_it_did(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, recording_mailer: Any
) -> None:
    mailer = recording_mailer(failing=True)
    env = commands_use_test_database
    env.setattr(ops, "build_mailer", lambda _settings: mailer)
    env.setenv("PAROLES_LLM_MONTHLY_BUDGET_EUR", "10")
    env.setenv("PAROLES_ALERT_EMAIL", OPERATOR)
    paid(engine, "now", "8.2")
    month = f"{datetime.now(UTC):%Y-%m}"

    failed = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "budget-alert"])
    mailer.failing = False
    sent = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "budget-alert"])
    again = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "budget-alert"])

    assert failed.exit_code == 1
    assert sent.exit_code == 0, sent.output
    assert f"Alert sent: 82 % of the LLM budget of {month} (8.20 of 10.00 €)" in sent.output
    assert again.exit_code == 0, again.output
    assert f"Alert already sent for {month}" in again.output
    assert [mail.to for mail in mailer.sent] == [OPERATOR]
    assert OPERATOR not in failed.output + sent.output + again.output


async def test_ops_budget_alert_stops_without_an_address_to_write_to(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, recording_mailer: Any
) -> None:
    mailer = recording_mailer()
    env = commands_use_test_database
    env.setattr(ops, "build_mailer", lambda _settings: mailer)
    env.delenv("PAROLES_ALERT_EMAIL", raising=False)
    paid(engine, "now", "100")

    unset = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "budget-alert"])

    assert unset.exit_code == 1
    assert "PAROLES_ALERT_EMAIL" in unset.output
    assert mailer.sent == []
