# SPDX-License-Identifier: AGPL-3.0-or-later
"""Outgoing mail (roadmap S15). No server: the SMTP mailer talks to a fake of ``smtplib.SMTP``.

Fictional addresses (example.org) and synthetic text.
"""

import smtplib
import ssl
from email.message import EmailMessage
from typing import Any, Self

import pytest
from pydantic import SecretStr

from paroles.adapters.mail.build import build_mailer
from paroles.adapters.mail.console import ConsoleMailer
from paroles.adapters.mail.smtp import SmtpMailer
from paroles.domain.errors import ConfigurationError, MailError
from paroles.logging import configure_logging
from paroles.ports.mail import Mail
from paroles.settings import Settings

TO = "camille@example.org"
SENDER = "ne-pas-repondre@example.org"
MAIL = Mail(to=TO, subject="Accuse de reception temoin", body="Corps temoin du message.\n")
DB_URL = "postgresql+psycopg://user:unused@localhost:1/unused"


class FakeSmtp:
    """Stands for ``smtplib.SMTP``: records what the mailer does with its server."""

    def __init__(self, calls: list[Any], failure: Exception | None = None) -> None:
        self.calls = calls
        self._failure = failure

    def __call__(self, host: str, port: int, *, timeout: float) -> Self:
        self.calls.append(("connect", host, port, timeout))
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.calls.append(("quit",))

    def starttls(self, *, context: ssl.SSLContext) -> None:
        # A context that checks the certificate of the server and its name.
        assert context.verify_mode is ssl.CERT_REQUIRED
        assert context.check_hostname
        self.calls.append(("starttls",))

    def login(self, user: str, password: str) -> None:
        self.calls.append(("login", user, password))

    def send_message(self, message: EmailMessage) -> None:
        if self._failure is not None:
            raise self._failure
        self.calls.append(("send", message))


def smtp_mailer(fake: FakeSmtp, **changes: Any) -> SmtpMailer:
    options: dict[str, Any] = {
        "host": "smtp.example.org",
        "port": 587,
        "sender": SENDER,
        "username": "site",
        "password": "not-a-real-smtp-password",
        "starttls": True,
        "timeout_s": 7.5,
    }
    return SmtpMailer(**(options | changes), smtp=fake)


async def test_the_smtp_mailer_talks_starttls_to_its_host() -> None:
    calls: list[Any] = []

    await smtp_mailer(FakeSmtp(calls)).send(MAIL)

    assert calls[:3] == [
        ("connect", "smtp.example.org", 587, 7.5),
        ("starttls",),  # before the login: the password never travels in clear
        ("login", "site", "not-a-real-smtp-password"),
    ]
    assert [call[0] for call in calls[3:]] == ["send", "quit"]
    message = calls[3][1]
    assert (message["From"], message["To"], message["Subject"]) == (SENDER, TO, MAIL.subject)
    assert message.get_content() == MAIL.body


async def test_the_smtp_mailer_logs_in_only_with_an_account_and_may_skip_starttls() -> None:
    calls: list[Any] = []

    await smtp_mailer(FakeSmtp(calls), username=None, password=None, starttls=False).send(MAIL)

    assert [call[0] for call in calls] == ["connect", "send", "quit"]


@pytest.mark.parametrize(
    "failure",
    [
        smtplib.SMTPRecipientsRefused({TO: (550, b"no such user")}),
        smtplib.SMTPServerDisconnected(f"lost while sending to {TO}"),
        TimeoutError(f"timed out sending to {TO}"),
        ConnectionRefusedError(f"refused for {TO}"),
    ],
    ids=lambda failure: type(failure).__name__,
)
async def test_the_smtp_mailer_turns_a_failure_into_a_mail_error_without_the_address(
    failure: Exception,
) -> None:
    with pytest.raises(MailError) as error:
        await smtp_mailer(FakeSmtp([], failure)).send(MAIL)

    assert type(failure).__name__ in str(error.value)  # what failed is still said
    assert TO not in str(error.value)
    assert "camille" not in repr(error.value)
    # Nothing of the original error travels with it: a logged traceback would show the address.
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


async def test_an_address_that_would_add_a_header_is_refused_without_being_quoted() -> None:
    calls: list[Any] = []
    forged = Mail(to=f"{TO}\nBcc: autre@example.org", subject=MAIL.subject, body=MAIL.body)

    with pytest.raises(MailError) as error:
        await smtp_mailer(FakeSmtp(calls)).send(forged)

    assert calls == []  # nothing was sent, no server was reached
    assert "example.org" not in str(error.value)
    assert error.value.__cause__ is None


async def test_the_console_mailer_logs_neither_the_address_nor_the_body(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    capsys.readouterr()

    await ConsoleMailer().send(MAIL)

    logged = capsys.readouterr().out
    assert "mail_not_sent" in logged
    assert MAIL.subject in logged
    assert TO not in logged
    assert "camille" not in logged
    assert "Corps temoin" not in logged


# S19 (ADR-0032): in development nothing is sent, so the maintainer signs in with the link the
# console prints. Only the link: the address and the body stay out of the log. Production refuses
# the console backend (Settings), so no link is ever printed there.
async def test_the_console_mailer_prints_the_sign_in_link_and_still_not_the_address(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    link = "http://127.0.0.1:3000/connexion/lien#jeton-temoin"
    capsys.readouterr()

    await ConsoleMailer().send(
        Mail(to=TO, subject=MAIL.subject, body=f"Ouvrez {link}\n", console_link=link)
    )
    await ConsoleMailer().send(MAIL)

    first, second = capsys.readouterr().out.strip().splitlines()
    assert link in first
    assert "jeton-temoin" not in second  # a mail without a link prints none
    for line in (first, second):
        assert TO not in line
        assert "camille" not in line
        assert "Ouvrez" not in line


def test_a_mail_has_no_console_link_unless_given_one() -> None:
    assert MAIL.console_link is None


def test_the_mailer_is_the_one_of_the_settings() -> None:
    console = Settings(_env_file=None, database_url=DB_URL)
    smtp = Settings(
        _env_file=None,
        database_url=DB_URL,
        mail_backend="smtp",
        smtp_host="smtp.example.org",
        mail_from=SENDER,
        smtp_password=SecretStr("not-a-real-smtp-password"),
    )

    assert isinstance(build_mailer(console), ConsoleMailer)
    assert isinstance(build_mailer(smtp), SmtpMailer)
    for missing in ("smtp_host", "mail_from"):
        incomplete = smtp.model_copy(update={missing: None})
        with pytest.raises(ConfigurationError, match=f"PAROLES_{missing.upper()}"):
            build_mailer(incomplete)
