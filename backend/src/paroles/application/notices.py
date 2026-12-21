# SPDX-License-Identifier: AGPL-3.0-or-later
"""The messages the site sends about a notice or a request for a right of reply (roadmap
S15), and about a moderator's decision on a contribution (S25). French, plain text.

A message holds nothing its recipient wrote in the form (no explanation, no name, no reply):
the site never relays the words of a stranger to an address a stranger chose. A decision's
message holds what its moderator wrote for the author, never the words of the contribution nor
the name of the moderator.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from types import MappingProxyType
from uuid import UUID

from paroles.domain.enums import ModerationActionKind, ReportCategory
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import PersonId, StatementId
from paroles.domain.moderation import ModerationAction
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


def french_day(day: date) -> str:
    """``1er juin 2027``."""
    number = "1er" if day.day == 1 else str(day.day)
    return f"{number} {_MONTHS[day.month - 1]} {day.year}"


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


# What a decision on a contribution does, and what is visible of it now: fixed words.
_DECIDED: Mapping[ModerationActionKind, str] = MappingProxyType(
    {
        ModerationActionKind.APPROVE: (
            "Décision : votre contribution est publiée, vérifiée par une personne.\n"
            "Elle est visible sur le site :"
        ),
        ModerationActionKind.REJECT: (
            "Décision : votre contribution n'est pas publiée.\n"
            "Elle n'est visible que de vous, dans votre compte."
        ),
    }
)


# What a decision on a proposed person does: fixed words (S25).
_DECIDED_ON_PERSON: Mapping[ModerationActionKind, str] = MappingProxyType(
    {
        ModerationActionKind.APPROVE: (
            "Décision : la personne que vous avez proposée est ajoutée au site.\n"
            "On peut désormais la chercher et proposer ses propos. Sa page :"
        ),
        ModerationActionKind.REJECT: (
            "Décision : la personne que vous avez proposée n'est pas ajoutée au site.\n"
            "Rien n'est écrit à son sujet ; votre proposition n'est visible que de vous, dans "
            "votre compte."
        ),
    }
)


def person_url(site_url: str, person_id: UUID) -> str:
    return f"{site_url.rstrip('/')}/personne/{person_id}"


def contribution_url(site_url: str, contribution_id: UUID) -> str:
    return f"{site_url.rstrip('/')}/compte/contributions/{contribution_id}"


_OUTSIDE = (
    "Vous pouvez aussi saisir un organisme certifié de règlement extrajudiciaire des\n"
    "litiges, ou le juge."
)
# What a decision favourable to its author leaves to contest: nothing.
_NOT_CONTESTED = frozenset({ModerationActionKind.APPROVE, ModerationActionKind.RESTORE})


def _redress(
    decision: ModerationAction,
    *,
    site_url: str,
    appealable_until: date | None,
    answers_an_appeal: bool,
) -> str:
    """How to contest the decision (⚠️ lawyer): one paragraph, after the decision's own."""
    page = contribution_url(site_url, decision.target_id)
    if decision.action in _NOT_CONTESTED:
        return ""
    if appealable_until is not None:
        return f"""
Vous pouvez contester cette décision une fois, jusqu'au {french_day(appealable_until)} inclus,
depuis la page de votre contribution :
{page}
Une personne de la modération l'examinera de nouveau. {_OUTSIDE}
"""
    if answers_an_appeal:
        return f"""
Cette décision répond à votre recours : elle est définitive sur le site. La façon de nous
joindre est décrite ici :
{_contact(site_url)}
{_OUTSIDE}
"""
    return f"""
Pour contester cette décision, la procédure et la façon de nous joindre sont décrites ici :
{_contact(site_url)}
{_OUTSIDE}
"""


def decision_mail(
    to: str,
    *,
    decision: ModerationAction,
    statement_id: StatementId | None,
    site_url: str,
    proposed_person: bool = False,
    person_id: PersonId | None = None,
    appealable_until: date | None = None,
    answers_an_appeal: bool = False,
) -> Mail:
    """The message that tells a contributor a moderator's decision on their contribution: the
    decision in fixed words, on whose initiative, the facts written for them and the ground,
    who took it, and how to contest it. ``statement_id``: the statement an approval published;
    ``proposed_person``: the contribution proposed a person (S25), whom an acceptance wrote
    (``person_id``). ``appealable_until``: the last day it may be appealed, when it may now
    (S25c); ``answers_an_appeal``: it answers its contributor's appeal, and is final.

    Raises:
        InvariantViolationError: If the facts of the decision were not written for its author,
            or it is no decision on a contribution with words for it.
    """
    if not decision.sent_to_author:
        raise InvariantViolationError("the facts of this decision were not written for its author")
    said = (_DECIDED_ON_PERSON if proposed_person else _DECIDED).get(decision.action)
    if said is None or decision.created_at is None:
        raise InvariantViolationError("no message for this decision")
    shown = "" if statement_id is None else f"\n{statement_url(site_url, statement_id)}"
    if person_id is not None:
        shown = f"\n{person_url(site_url, person_id)}"
    initiative = (
        "Elle répond à votre recours."
        if answers_an_appeal
        else "Elle fait suite à la relecture de votre contribution."
    )
    redress = _redress(
        decision,
        site_url=site_url,
        appealable_until=appealable_until,
        answers_an_appeal=answers_an_appeal,
    )
    body = f"""Bonjour,

Une décision a été prise sur votre contribution. {initiative}

Référence de la décision : {decision.id}
Décision prise le {french_moment(decision.created_at)}
Contribution concernée :
{contribution_url(site_url, decision.target_id)}

{said}{shown}

Faits et circonstances :
{decision.facts_and_circumstances}

Motif :
{decision.legal_or_policy_ground}

Cette décision a été prise par une personne de la modération, pas de façon automatique.
{redress}
Ce message est envoyé automatiquement à l'adresse de votre compte.
"""
    return Mail(to=to, subject=f"Décision de modération (référence {decision.id})", body=body)
