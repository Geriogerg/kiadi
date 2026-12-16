# SPDX-License-Identifier: AGPL-3.0-or-later
"""The mail backend of development: nothing leaves the machine."""

import structlog

from paroles.ports.mail import Mail

logger = structlog.get_logger(__name__)


class ConsoleMailer:
    """Sends nothing. Logs that a message would leave, with its subject and the sign-in link it
    carries, if any (to sign in locally): the address and the body are personal data."""

    async def send(self, mail: Mail) -> None:
        if mail.console_link is None:
            logger.info("mail_not_sent", backend="console", subject=mail.subject)
        else:
            logger.info(
                "mail_not_sent", backend="console", subject=mail.subject, link=mail.console_link
            )
