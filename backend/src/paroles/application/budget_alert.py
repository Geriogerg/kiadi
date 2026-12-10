# SPDX-License-Identifier: AGPL-3.0-or-later
"""The warning sent to the operator when the month's LLM spending nears its budget (roadmap
S16, ADR-0028).

At the budget itself, nothing more is classified nor summarized until the next month: the
operator is told at 80 %, once a month. An alert the mail server did not take is not recorded
as sent, so the next run sends it. The run is a command of the daily schedule.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from paroles.domain.stance import BUDGET_ALERT_SHARE, budget_alert_due, month_start
from paroles.ports.mail import Mail, Mailer
from paroles.ports.repositories import UnitOfWork

# The audit event that says the alert of a month has left.
ALERT_SENT = "llm_budget_alert_sent"


@dataclass(frozen=True, slots=True)
class BudgetAlert:
    """What a run found and did. ``under``: the spending has not reached the threshold."""

    status: Literal["sent", "already_sent", "under"]
    month: str
    spent_eur: float
    budget_eur: float

    @property
    def share(self) -> float:
        """The part of the budget that is spent, 1.0 being the whole of it."""
        return self.spent_eur / self.budget_eur if self.budget_eur else 0.0


def _euros(amount: float) -> str:
    return f"{amount:.2f}".replace(".", ",") + " €"


def _percent(share: float) -> str:
    return f"{share * 100:.0f} %"


def alert_mail(to: str, alert: BudgetAlert) -> Mail:
    """The message to the operator: figures of the ledger only."""
    share = _percent(alert.share)
    return Mail(
        to=to,
        subject=f"[paroles] Budget LLM de {alert.month} : {share} dépensés",
        body=(
            f"Les appels au LLM de {alert.month} ont coûté {_euros(alert.spent_eur)} sur un "
            f"budget mensuel de {_euros(alert.budget_eur)}, soit {share}.\n\n"
            "Une fois le budget atteint, plus aucun passage n'est classé et plus aucune "
            "synthèse n'est écrite jusqu'au mois suivant : les recherches affichent leurs "
            "passages sans classement.\n\n"
            f"Détail par jour : paroles ops costs --month {alert.month}\n"
            "Budget : PAROLES_LLM_MONTHLY_BUDGET_EUR\n\n"
            "Ce message est envoyé une fois par mois, à partir de "
            f"{_percent(BUDGET_ALERT_SHARE)} du budget.\n"
        ),
    )


class AlertOnBudget:
    """Args:
    to: The address of the operator (``PAROLES_ALERT_EMAIL``); never logged nor recorded.
    monthly_budget_eur: The ceiling the spending of a UTC month is compared with.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        mailer: Mailer,
        *,
        to: str,
        monthly_budget_eur: float,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._mailer = mailer
        self._to = to
        self._budget = monthly_budget_eur
        self._clock = clock

    async def run(self) -> BudgetAlert:
        """Send the alert of the current month if it is due and has not left yet.

        Raises:
            MailError: If the mail server did not take the message; nothing is recorded.
        """
        start = month_start(self._clock())
        month = f"{start:%Y-%m}"
        async with self._uow_factory() as uow:
            spent = await uow.llm_usage.spent_since(start)
            found = BudgetAlert("under", month, spent, self._budget)
            if not budget_alert_due(spent, self._budget):
                return found
            if await uow.audit.happened(ALERT_SENT, details={"month": month}):
                return BudgetAlert("already_sent", month, spent, self._budget)
            sent = BudgetAlert("sent", month, spent, self._budget)
            await self._mailer.send(alert_mail(self._to, sent))
            await uow.audit.record(
                ALERT_SENT,
                details={"month": month, "spent_eur": spent, "budget_eur": self._budget},
            )
            await uow.commit()
        return sent
