# SPDX-License-Identifier: AGPL-3.0-or-later
"""The messages the site sends about a notice (roadmap S15). Fictional address."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from paroles.application.notices import (
    CATEGORY_LABELS,
    acknowledgment,
    decision_mail,
    reply_acknowledgment,
)
from paroles.domain.enums import DecisionTarget, ModerationActionKind, ReportCategory
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, ModerationActionId, StatementId, UserId
from paroles.domain.moderation import ModerationAction

STATEMENT = StatementId(UUID("018f0000-0000-7000-8000-000000000001"))
REFERENCE = "018f0000-0000-7000-8000-0000000000aa"


@pytest.mark.parametrize("category", list(ReportCategory), ids=str)
def test_the_acknowledgment_names_every_category_in_french(category: ReportCategory) -> None:
    mail = acknowledgment(
        "camille@example.org",
        reference=REFERENCE,
        category=category,
        statement_id=STATEMENT,
        received_at=datetime(2026, 12, 1, 23, 5, tzinfo=UTC),
        site_url="https://paroles.example",
    )

    assert mail.to == "camille@example.org"
    assert CATEGORY_LABELS[category] in mail.body
    assert category.value not in mail.body  # never the internal code
    assert REFERENCE in mail.body
    assert "reçu le 1er décembre 2026 à 23 h 05 (UTC)" in mail.body
    assert f"https://paroles.example/parole/{STATEMENT}\n" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body
    assert "camille" not in mail.body
    assert len(set(CATEGORY_LABELS.values())) == len(ReportCategory)


def test_an_acknowledgment_without_a_known_statement_has_no_link_to_it() -> None:
    mail = acknowledgment(
        "camille@example.org",
        reference=REFERENCE,
        category=ReportCategory.OTHER,
        statement_id=None,
        received_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC),
        site_url="https://paroles.example/",
    )

    assert "/parole/" not in mail.body
    assert "Prise de parole" not in mail.body
    assert "Motif : Autre problème\n\nVotre signalement" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body


def test_the_acknowledgment_of_a_reply_request_names_its_statement_and_where_to_write() -> None:
    mail = reply_acknowledgment(
        "camille@example.org",
        reference=REFERENCE,
        statement_id=STATEMENT,
        received_at=datetime(2026, 12, 1, 23, 5, tzinfo=UTC),
        site_url="https://paroles.example/",
    )

    assert mail.to == "camille@example.org"
    assert mail.subject == f"Demande de droit de réponse reçue (référence {REFERENCE})"
    assert "Nous avons bien reçu votre demande de droit de réponse." in mail.body
    assert f"Référence : {REFERENCE}\n" in mail.body
    assert "Demande reçue le 1er décembre 2026 à 23 h 05 (UTC)\n" in mail.body
    assert f"Prise de parole concernée :\nhttps://paroles.example/parole/{STATEMENT}\n" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body
    # Nothing is promised before who asks was checked, and nothing of a notice is said.
    assert "nous vérifions qui fait\nla demande" in mail.body
    assert "signalement" not in mail.body.casefold()
    assert "camille" not in mail.body


# --- The decisions on a contribution (S25) ----------------------------------------------------

CONTRIBUTION = ContributionId(UUID("018f0000-0000-7000-8000-0000000000c1"))
MODERATOR = UserId(UUID("018f0000-0000-7000-8000-0000000000d1"))
FACTS = "Les mots sont sur la copie de la page, dans une phrase de la personne."
GROUND = "Règles de contribution, point 2 : des mots de la personne, sourcés."


def decided(action: ModerationActionKind, *, sent_to_author: bool = True) -> ModerationAction:
    return ModerationAction(
        id=ModerationActionId(UUID(REFERENCE)),
        target_type=DecisionTarget.CONTRIBUTION,
        target_id=CONTRIBUTION,
        action=action,
        facts_and_circumstances=FACTS,
        legal_or_policy_ground=GROUND,
        decided_by=MODERATOR,
        sent_to_author=sent_to_author,
        created_at=datetime(2026, 12, 19, 10, 30, tzinfo=UTC),
    )


# S25-a37 (AC1): the contributor is told the decision in fixed words, what is visible now, the
# facts and the ground the moderator wrote, that a person took it, and how to contest it.
@pytest.mark.parametrize(
    ("action", "said", "statement_id"),
    [
        (ModerationActionKind.APPROVE, "Décision : votre contribution est publiée", STATEMENT),
        (ModerationActionKind.REJECT, "Décision : votre contribution n'est pas publiée", None),
    ],
    ids=str,
)
def test_a_decision_mail_gives_the_decision_its_reasons_and_who_took_it(
    action: ModerationActionKind, said: str, statement_id: StatementId | None
) -> None:
    mail = decision_mail(
        "camille@example.org",
        decision=decided(action),
        statement_id=statement_id,
        site_url="https://paroles.example/",
    )

    assert mail.to == "camille@example.org"
    assert said in mail.body
    assert action.value not in mail.body  # never the internal code
    assert REFERENCE in mail.body
    assert "le 19 décembre 2026 à 10 h 30 (UTC)" in mail.body
    assert f"https://paroles.example/compte/contributions/{CONTRIBUTION}\n" in mail.body
    assert FACTS in mail.body
    assert GROUND in mail.body
    assert "par une personne de la modération, pas de façon automatique" in mail.body
    assert "https://paroles.example/contact-dsa\n" in mail.body
    if statement_id is None:
        assert "/parole/" not in mail.body
    else:
        assert f"https://paroles.example/parole/{statement_id}\n" in mail.body


# S25-a38: the subject names no one and quotes nothing: a reference only.
@pytest.mark.parametrize("action", [ModerationActionKind.APPROVE, ModerationActionKind.REJECT])
def test_a_decision_mail_subject_never_names_anyone_nor_quotes_words(
    action: ModerationActionKind,
) -> None:
    mail = decision_mail(
        "camille@example.org",
        decision=decided(action),
        statement_id=None,
        site_url="https://paroles.example",
    )

    assert mail.subject == f"Décision de modération (référence {REFERENCE})"
    assert "camille" not in mail.body
    assert str(MODERATOR) not in mail.body


# S25-a39: facts a moderator did not write for the author (S15's decisions) are never mailed.
def test_facts_not_written_for_the_author_are_never_sent() -> None:
    with pytest.raises(InvariantViolationError):
        decision_mail(
            "camille@example.org",
            decision=decided(ModerationActionKind.REJECT, sent_to_author=False),
            statement_id=None,
            site_url="https://paroles.example",
        )
