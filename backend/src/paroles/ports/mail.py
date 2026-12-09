# SPDX-License-Identifier: AGPL-3.0-or-later
"""Outgoing mail (roadmap S15): the acknowledgment of a notice."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Mail:
    """One plain-text message to one address. The address is personal data: never logged."""

    to: str
    subject: str
    body: str


class Mailer(Protocol):
    async def send(self, mail: Mail) -> None:
        """Hand the message to the mail server.

        Raises:
            MailError: If it could not be handed over. The message never holds the address.
        """
        ...
