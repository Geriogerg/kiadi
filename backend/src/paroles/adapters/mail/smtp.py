# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mail through an SMTP server, with the standard library (roadmap S15)."""

import asyncio
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any

from paroles.domain.errors import MailError
from paroles.ports.mail import Mail


class SmtpMailer:
    """One connection per message: STARTTLS (unless turned off), a login if an account is
    given, then the message. ``smtplib`` blocks, so it runs in a thread."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        sender: str,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = True,
        timeout_s: float = 10.0,
        smtp: Callable[..., Any] = smtplib.SMTP,
    ) -> None:
        self._host = host
        self._port = port
        self._sender = sender
        self._username = username
        self._password = password
        self._starttls = starttls
        self._timeout_s = timeout_s
        self._smtp = smtp

    async def send(self, mail: Mail) -> None:
        # An error of the server or of the network may quote the address ("recipient refused"):
        # only its kind is kept, and nothing of it travels with the MailError.
        try:
            message = self._message(mail)
        except ValueError:  # a line break in a header: an address that would add one
            raise MailError("the message could not be built (ValueError)") from None
        try:
            await asyncio.to_thread(self._deliver, message)
        except (smtplib.SMTPException, OSError) as failure:
            raise MailError(
                f"the mail server did not take the message ({type(failure).__name__})"
            ) from None

    def _message(self, mail: Mail) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = mail.to
        message["Subject"] = mail.subject
        message.set_content(mail.body)
        return message

    def _deliver(self, message: EmailMessage) -> None:
        with self._smtp(self._host, self._port, timeout=self._timeout_s) as server:
            if self._starttls:
                server.starttls(context=ssl.create_default_context())
            if self._username is not None and self._password is not None:
                server.login(self._username, self._password)
            server.send_message(message)
