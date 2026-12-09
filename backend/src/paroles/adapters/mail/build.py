# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mailer the settings name."""

from paroles.adapters.mail.console import ConsoleMailer
from paroles.adapters.mail.smtp import SmtpMailer
from paroles.domain.errors import ConfigurationError
from paroles.ports.mail import Mailer
from paroles.settings import Settings


def build_mailer(settings: Settings) -> Mailer:
    """``ConsoleMailer`` (sends nothing) or ``SmtpMailer``, by ``PAROLES_MAIL_BACKEND``.

    Raises:
        ConfigurationError: If the SMTP backend lacks its host or its sender.
    """
    if settings.mail_backend == "console":
        return ConsoleMailer()
    if settings.smtp_host is None:
        raise ConfigurationError("the SMTP mail backend needs its host (PAROLES_SMTP_HOST)")
    if settings.mail_from is None:
        raise ConfigurationError("the SMTP mail backend needs its sender (PAROLES_MAIL_FROM)")
    password = settings.smtp_password
    return SmtpMailer(
        host=settings.smtp_host,
        port=settings.smtp_port,
        sender=settings.mail_from,
        username=settings.smtp_username,
        password=None if password is None else password.get_secret_value(),
        starttls=settings.smtp_starttls,
        timeout_s=settings.mail_timeout_s,
    )
