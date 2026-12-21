# SPDX-License-Identifier: AGPL-3.0-or-later
"""The messages the site sends about a notice (roadmap S15). Fictional address."""

from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from paroles.application.notices import (
    CATEGORY_LABELS,
    acknowledgment,
    decision_mail,
    reply_acknowledgment,
    report_decision_mail,
)
from paroles.domain.enums import (
    DecisionTarget,
    ModerationActionKind,
    ReportCategory,
    ReportStatus,
    ReportTargetType,
)
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import ContributionId, ModerationActionId, ReportId, StatementId, UserId
from paroles.domain.moderation import ModerationAction, Report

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
    assert "Elle fait suite à la relecture de votre contribution." in mail.body
    # A refusal past its window, or already appealed, is contested by writing to us; an
    # approval is not contested (S25c).
    assert ("https://paroles.example/contact-dsa\n" in mail.body) is (
        action is ModerationActionKind.REJECT
    )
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


# S25c-c28 (AC1, ⚠️ lawyer): a refusal that may be appealed says until when, from where, and the
# outside redress; the answer to an appeal says so and that it is final on the site, with the
# contact point and the outside redress. One paragraph of redress per case; none for an
# approval.
def test_a_refusal_mail_offers_the_appeal_until_its_last_day_and_an_appeals_answer_is_final() -> (
    None
):
    site = "https://paroles.example"
    page = f"{site}/compte/contributions/{CONTRIBUTION}"
    outside = "organisme certifié de règlement extrajudiciaire des\nlitiges, ou le juge"
    refusal = decision_mail(
        "camille@example.org",
        decision=decided(ModerationActionKind.REJECT),
        statement_id=None,
        site_url=site,
        appealable_until=date(2027, 6, 1),
    )
    assert "jusqu'au 1er juin 2027 inclus" in refusal.body
    assert f"depuis la page de votre contribution :\n{page}\n" in refusal.body
    assert refusal.body.count(outside) == 1
    assert "/contact-dsa" not in refusal.body
    assert "définitive" not in refusal.body

    upheld = decision_mail(
        "camille@example.org",
        decision=decided(ModerationActionKind.REJECT),
        statement_id=None,
        site_url=site,
        answers_an_appeal=True,
    )
    assert "Elle répond à votre recours." in upheld.body
    assert "relecture" not in upheld.body
    assert "Cette décision répond à votre recours : elle est définitive sur le site." in upheld.body
    assert f"{site}/contact-dsa\n" in upheld.body
    assert upheld.body.count(outside) == 1
    assert "jusqu'au" not in upheld.body

    reversed_ = decision_mail(
        "camille@example.org",
        decision=decided(ModerationActionKind.APPROVE),
        statement_id=STATEMENT,
        site_url=site,
        answers_an_appeal=True,
    )
    assert "Elle répond à votre recours." in reversed_.body
    assert "contester" not in reversed_.body
    assert "extrajudiciaire" not in reversed_.body


# --- The decisions on a published statement, and the notifiers (S25c) ------------------------

SITE = "https://paroles.example"
NOTIFIER_REPORT = ReportId(UUID("018f0000-0000-7000-8000-0000000000e1"))
EXPLANATION = "Explication inventée : ces mots sont d'un autre orateur de la séance."
OUTSIDE = "organisme certifié de règlement extrajudiciaire des\nlitiges, ou le juge"


def on_statement(action: ModerationActionKind) -> ModerationAction:
    return ModerationAction(
        id=ModerationActionId(UUID(REFERENCE)),
        target_type=DecisionTarget.STATEMENT,
        target_id=STATEMENT,
        action=action,
        facts_and_circumstances=FACTS,
        legal_or_policy_ground=GROUND,
        decided_by=MODERATOR,
        sent_to_author=True,
        created_at=datetime(2026, 12, 21, 8, 15, tzinfo=UTC),
    )


# S25c-c36 (AC1, ⚠️ lawyer): the contributor of a published statement is told what the decision
# did and what is visible now, on whose initiative (a report, the moderation, their appeal),
# with its facts and its ground, and one paragraph of redress: the appeal on the site until its
# last day for a hide; none for a restore; the contact point and the outside redress for a legal
# removal or an appeal's answer.
@pytest.mark.parametrize(
    ("action", "named", "said", "initiative", "redress"),
    [
        (
            ModerationActionKind.HIDE,
            {"reported": True, "appealable_until": date(2027, 6, 21)},
            "Décision : le propos publié à partir de votre contribution est masqué.",
            "Elle fait suite à un signalement.",
            "jusqu'au 21 juin 2027 inclus",
        ),
        (
            ModerationActionKind.HIDE,
            {"appealable_until": date(2027, 6, 21)},
            "Décision : le propos publié à partir de votre contribution est masqué.",
            "Elle est prise à l'initiative de la modération.",
            "jusqu'au 21 juin 2027 inclus",
        ),
        (
            ModerationActionKind.REMOVE_LEGAL,
            {"reported": True},
            "Décision : le propos publié à partir de votre contribution est retiré pour un motif",
            "Elle fait suite à un signalement.",
            "Ce retrait pour un motif légal ne peut pas être contesté sur le site.",
        ),
        (
            ModerationActionKind.RESTORE,
            {"answers_an_appeal": True},
            "Décision : le propos publié à partir de votre contribution est de nouveau public.",
            "Elle répond à votre recours.",
            None,
        ),
        (
            ModerationActionKind.UPHOLD,
            {"answers_an_appeal": True},
            "Décision : le propos publié à partir de votre contribution reste masqué.",
            "Elle répond à votre recours.",
            "Cette décision répond à votre recours : elle est définitive sur le site.",
        ),
    ],
    ids=["hide-reported", "hide-own", "remove-legal", "restore-appeal", "uphold"],
)
def test_a_statement_decision_mail_says_what_is_visible_on_whose_initiative_and_how_to_contest(
    action: ModerationActionKind,
    named: dict[str, object],
    said: str,
    initiative: str,
    redress: str | None,
) -> None:
    mail = decision_mail(
        "camille@example.org",
        decision=on_statement(action),
        statement_id=STATEMENT,
        site_url=SITE,
        contribution_id=CONTRIBUTION,
        **named,  # type: ignore[arg-type]  # the parameters of each case
    )

    page = f"{SITE}/compte/contributions/{CONTRIBUTION}"
    assert mail.subject == f"Décision de modération (référence {REFERENCE})"
    assert "Une décision a été prise sur le propos publié à partir de votre contribution." in (
        mail.body
    )
    assert said in mail.body
    assert initiative in mail.body
    assert f"Contribution concernée :\n{page}\n" in mail.body
    assert FACTS in mail.body
    assert GROUND in mail.body
    assert action.value not in mail.body
    # The statement's page only while it is public.
    assert (f"{SITE}/parole/{STATEMENT}\n" in mail.body) is (action is ModerationActionKind.RESTORE)
    if redress is None:
        assert "contester" not in mail.body
        assert "extrajudiciaire" not in mail.body
    else:
        assert redress in mail.body
        assert mail.body.count(OUTSIDE) == 1
        assert (f"{SITE}/contact-dsa\n" in mail.body) is (action is not ModerationActionKind.HIDE)


def a_report(category: ReportCategory = ReportCategory.OUT_OF_CONTEXT) -> Report:
    return Report(
        id=NOTIFIER_REPORT,
        target_type=ReportTargetType.STATEMENT,
        target_id=STATEMENT,
        statement_id=STATEMENT,
        category=category,
        explanation=EXPLANATION,
        reporter_name="Dominique Exemple",
        status=ReportStatus.ACTIONED,
        created_at=datetime(2026, 12, 20, 18, 0, tzinfo=UTC),
    )


# S25c-c37 (AC1, ⚠️ lawyer): the notifier is told the decision on their report in fixed words,
# when it was taken, its ground (never its facts, which may describe the contributor's case),
# that a person took it, and how to contest it; nothing they wrote, nothing about anyone.
@pytest.mark.parametrize(
    ("action", "public", "said"),
    [
        (
            ModerationActionKind.HIDE,
            False,
            "Le contenu signalé est masqué : il n'est plus visible sur le site.",
        ),
        (
            ModerationActionKind.REMOVE_LEGAL,
            False,
            "Le contenu signalé est retiré pour un motif légal : il n'est plus visible sur le"
            " site.",
        ),
        (
            ModerationActionKind.REJECT_REPORT,
            True,
            "Aucune mesure n'est prise sur le contenu signalé. Il reste visible sur le site :",
        ),
        (ModerationActionKind.REJECT_REPORT, False, "Aucune mesure n'est prise sur le contenu"),
        (
            ModerationActionKind.RESTORE,
            True,
            "Après un nouvel examen, le contenu signalé est de nouveau visible sur le site :",
        ),
    ],
    ids=["hide", "remove-legal", "reject-public", "reject-hidden", "restore"],
)
def test_the_notifier_gets_the_decision_its_ground_and_how_to_contest_never_the_facts(
    action: ModerationActionKind, said: str, *, public: bool
) -> None:
    decision = on_statement(ModerationActionKind.HIDE)
    if action is ModerationActionKind.REJECT_REPORT:
        decision = ModerationAction(
            id=decision.id,
            target_type=DecisionTarget.REPORT,
            target_id=NOTIFIER_REPORT,
            action=action,
            facts_and_circumstances=FACTS,
            legal_or_policy_ground=GROUND,
            decided_by=MODERATOR,
            report_id=NOTIFIER_REPORT,
            created_at=decision.created_at,
        )
    elif action is not ModerationActionKind.HIDE:
        decision = on_statement(action)

    mail = report_decision_mail(
        "dominique@example.org",
        report=a_report(),
        decision=decision,
        statement_public=public,
        site_url=f"{SITE}/",
    )

    assert mail.to == "dominique@example.org"
    assert mail.subject == f"Suite donnée à votre signalement (référence {NOTIFIER_REPORT})"
    assert said in mail.body
    assert "reçu le 20 décembre 2026 à 18 h 00 (UTC)" in mail.body
    assert f"Motif : {CATEGORY_LABELS[ReportCategory.OUT_OF_CONTEXT]}" in mail.body
    assert "prise le 21 décembre 2026 à 8 h 15 (UTC)" in mail.body
    assert f"Fondement :\n{GROUND}\n" in mail.body
    assert "par une personne de la modération, pas de façon automatique" in mail.body
    assert f"{SITE}/contact-dsa#contester\n" in mail.body
    assert mail.body.count(OUTSIDE) == 1
    assert (f"{SITE}/parole/{STATEMENT}\n" in mail.body) is public
    # Never the facts, what the notifier wrote, their name, nor the contributor.
    for never in (FACTS, EXPLANATION, "Dominique", "/compte/contributions", action.value):
        assert never not in mail.body
