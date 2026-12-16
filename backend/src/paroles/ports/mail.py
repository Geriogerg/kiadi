# SPDX-License-Identifier: AGPL-3.0-or-later
"""Outgoing mail (roadmap S15): the acknowledgment of a notice; the sign-in links (S19)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Mail:
    """One plain-text message to one address. The address is personal data: never logged.

    ``console_link`` is the sign-in link the message carries, if any: the development backend,
    which sends nothing, prints it so that one can still sign in (ADR-0032). It is never sent
    apart from the body, and production refuses that backend.
    """

    to: str
    subject: str
    body: str
    console_link: str | None = None


class Mailer(Protocol):
    async def send(self, mail: Mail) -> None:
        """Hand the message to the mail server.

        Raises:
            MailError: If it could not be handed over. The message never holds the address.
        """
        ...
