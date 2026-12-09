# SPDX-License-Identifier: AGPL-3.0-or-later
"""The messages the site sends about a notice or a request for a right of reply (roadmap
S15). French, plain text.

A message holds nothing its recipient wrote in the form (no explanation, no name, no reply):
the site never relays the words of a stranger to an address a stranger chose.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from types import MappingProxyType

from paroles.domain.enums import ReportCategory
from paroles.domain.ids import StatementId
from paroles.ports.mail import Mail

CATEGORY_LABELS: Mapping[ReportCategory, str] = MappingProxyType(
    {
        ReportCategory.DEFAMATION: "Diffamation",
        ReportCategory.WRONG_ATTRIBUTION: "Propos attribué à la mauvaise personne",
        ReportCategory.OUT_OF_CONTEXT: "Propos sorti de son contexte",
        ReportCategory.NOT_A_QUOTE: "Texte qui n'est pas une citation de la personne",
        ReportCategory.PRIVACY: "Atteinte à la vie privée",
        ReportCategory.PRIVATE_PERSON: "Personne qui n'est pas une personnalité publique",
        ReportCategory.FAKE_OR_DEEPFAKE: "Contenu truqué ou fabriqué",
        ReportCategory.COPYRIGHT: "Atteinte au droit d'auteur",
        ReportCategory.OTHER_ILLEGAL: "Autre contenu illicite",
        ReportCategory.OTHER: "Autre problème",
    }
)
_MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def french_moment(moment: datetime) -> str:
    """``1er décembre 2026 à 23 h 05 (UTC)``."""
    utc = moment.astimezone(UTC)
    day = "1er" if utc.day == 1 else str(utc.day)
    return f"{day} {_MONTHS[utc.month - 1]} {utc.year} à {utc.hour} h {utc.minute:02d} (UTC)"


def statement_url(site_url: str, statement_id: StatementId) -> str:
    return f"{site_url.rstrip('/')}/parole/{statement_id}"


def _about(site_url: str, statement_id: StatementId | None) -> str:
    """The lines that name the statement a message is about; none when it is not known."""
    if statement_id is None:
        return ""
    return f"Prise de parole concernée :\n{statement_url(site_url, statement_id)}\n"


def _contact(site_url: str) -> str:
    return f"{site_url.rstrip('/')}/contact-dsa"


def acknowledgment(
    to: str,
    *,
    reference: str,
    category: ReportCategory,
    statement_id: StatementId | None,
    received_at: datetime,
    site_url: str,
) -> Mail:
    """The acknowledgment of a notice, for the address its sender gave.

    ``statement_id`` is the statement the notice is about, or holds the passage it is about;
    None when it is no longer known (a late acknowledgment of a passage cut again since).
    """
    body = f"""Bonjour,

Nous avons bien reçu votre signalement.

Référence : {reference}
Signalement reçu le {french_moment(received_at)}
Motif : {CATEGORY_LABELS[category]}
{_about(site_url, statement_id)}
Votre signalement sera examiné par une personne. Conservez cette référence : elle permet de
retrouver votre signalement.

La procédure de signalement et la façon de nous joindre sont décrites ici :
{_contact(site_url)}

Ce message est envoyé automatiquement à l'adresse indiquée dans le formulaire de signalement.
Si vous n'avez rien signalé, vous pouvez l'ignorer.
"""
    return Mail(to=to, subject=f"Signalement reçu (référence {reference})", body=body)


def reply_acknowledgment(
    to: str,
    *,
    reference: str,
    statement_id: StatementId,
    received_at: datetime,
    site_url: str,
) -> Mail:
    """The acknowledgment of a request for a right of reply, for the address given with it."""
    body = f"""Bonjour,

Nous avons bien reçu votre demande de droit de réponse.

Référence : {reference}
Demande reçue le {french_moment(received_at)}
{_about(site_url, statement_id)}
Votre demande sera examinée par une personne. Avant toute publication, nous vérifions qui fait
la demande : nous pourrons vous écrire à cette adresse pour cela. Conservez cette référence :
elle permet de retrouver votre demande.

La façon de nous joindre est décrite ici :
{_contact(site_url)}

Ce message est envoyé automatiquement à l'adresse indiquée dans le formulaire de droit de
réponse. Si vous n'avez rien demandé, vous pouvez l'ignorer.
"""
    return Mail(
        to=to, subject=f"Demande de droit de réponse reçue (référence {reference})", body=body
    )
