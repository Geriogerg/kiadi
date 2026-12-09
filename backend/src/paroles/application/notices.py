# SPDX-License-Identifier: AGPL-3.0-or-later
"""The messages the site sends about a notice (roadmap S15). French, plain text."""

from paroles.domain.ids import ReportId
from paroles.ports.mail import Mail


def acknowledgment(to: str, report_id: ReportId) -> Mail:
    """The acknowledgment of a notice, for the address its sender gave."""
    return Mail(
        to=to,
        subject="Nous avons bien reçu votre signalement",
        body=f"Bonjour,\n\nNous avons bien reçu votre signalement.\n\nRéférence : {report_id}\n",
    )
