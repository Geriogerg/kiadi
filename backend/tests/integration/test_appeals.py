# SPDX-License-Identifier: AGPL-3.0-or-later
"""A contributor contests a moderator's decision, once, within six months (roadmap S25c,
ADR-0036).

The appeal reopens the refused contribution or the refused person: it waits for a moderator
again, flagged, and the moderator's answer reverses or upholds the refusal, for good. As the
application role; synthetic words of fictional persons, fictional accounts.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.retention import purge_expired, purge_snapshot_rows
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.notify_decisions import DecisionNotifier
from paroles.domain.accounts import email_lookup_hash
from paroles.domain.contributor_tier import ContributorTier, TierRule, contributor_tier
from paroles.domain.enums import (
    AppealStatus,
    ContributionStatus,
    PersonKind,
)
from paroles.domain.errors import AccountGoneError, AppealRefusal, AppealRefusedError
from paroles.domain.ids import ContributionId, ModerationActionId, uuid7
from paroles.domain.review import Approvable

from .conftest import AUTH_SECRET, PII_KEY, paused, waiting_for_the_account
from .test_decide_persons import (
    FACTS as PERSON_FACTS,
)
from .test_decide_persons import (
    GROUND as PERSON_GROUND,
)
from .test_decide_persons import (
    QID,
    REFUSED_FACTS,
    REFUSED_GROUND,
    Desk,
    FakeDirectory,
    desk,
    item,
)
from .test_review_contributions import FACTS, GROUND, OUTSIDE, PART, Review, review

pytestmark = pytest.mark.integration

__all__ = ["desk", "review"]  # the fixtures, used by name

ADDRESS = "camille@example.org"
SITE_URL = "https://paroles.example"
WHY = "Les mots sont dans l'article, au deuxième paragraphe : relisez la page."
REFUSAL_FACTS = "Les mots ne sont qu'une partie d'une phrase de la personne."
REFUSAL_GROUND = "Règles de contribution, point 3 : une phrase entière."


def contributions(review: Review) -> Contributions:
    return Contributions(review.site.uow, max_quote_chars=3000, clock=review.site.clock)


async def refused(
    review: Review, said: str = PART, **named: Any
) -> tuple[ContributionId, ModerationActionId]:
    """A contribution the checks held and a moderator refused: its decision."""
    held = await review.held(said)
    decided = await review.service(**named).reject(
        review.moderator, held, facts=REFUSAL_FACTS, ground=REFUSAL_GROUND
    )
    review.site.clock.advance(hours=1)
    return held, decided.action.id


async def with_address(review: Review) -> None:
    async with review.site.uow() as uow:
        await uow.users.set_address(
            review.site.account.id,
            email_hash=email_lookup_hash(ADDRESS, key=AUTH_SECRET),
            email_encrypted=FernetCipher(PII_KEY).encrypt(ADDRESS),
        )
        await uow.commit()


def notifier(review: Review, mailer: RecordingMailer) -> DecisionNotifier:
    return DecisionNotifier(
        review.site.uow, FernetCipher(PII_KEY), mailer, site_url=SITE_URL, clock=review.site.clock
    )


async def approve(review: Review, contribution_id: ContributionId, **named: Any) -> Any:
    preview = await review.service().preview(review.moderator, contribution_id)
    assert isinstance(preview.basis, Approvable), preview.basis
    return await review.service(**named).approve(
        review.moderator,
        contribution_id,
        facts=FACTS,
        ground=GROUND,
        expected_text=preview.basis.text,
        attestations=frozenset(preview.basis.needs),
    )


# S25c-c19 (AC2): an appeal reopens the refused contribution: it waits for a moderator again,
# flagged in the queue, its refusal kept as decided; its copy stays while the appeal is open,
# however old, so that it can still be approved on it.
async def test_an_appeal_reopens_a_refused_contribution_in_the_queue_even_after_a_purge(
    review: Review,
) -> None:
    site = review.site
    contribution_id, decision_id = await refused(review)
    decided_at = (await site.contribution(contribution_id)).decided_at

    view = await contributions(review).appeal(
        site.account, contribution_id, decision_id=decision_id, explanation=f"  {WHY}\n"
    )

    assert view.contribution.status is ContributionStatus.AWAITING_REVIEW
    assert view.contribution.decided_at == decided_at
    assert view.appeal is not None
    assert (view.appeal.status, view.appeal.decision_id, view.appeal.explanation) == (
        AppealStatus.OPEN,
        decision_id,
        WHY,
    )
    assert await site.rows(
        "SELECT decision_id, contribution_id, appellant_id, explanation, status, decided_at,"
        " outcome_id FROM appeal"
    ) == [(decision_id, contribution_id, site.account.id, WHY, "open", None, None)]
    assert await site.rows(
        "SELECT action, actor_id, details FROM audit_event"
        " WHERE action IN ('contribution.awaiting_review', 'appeal.received')"
        " AND actor_id = :account ORDER BY created_at, id",
        account=site.account.id,
    ) == [
        (
            "contribution.awaiting_review",
            site.account.id,
            {"from": "rejected", "to": "awaiting_review"},
        ),
        ("appeal.received", site.account.id, {"decision_id": str(decision_id)}),
    ]
    async with site.session_factory() as session:
        await purge_snapshot_rows(session, before=site.clock() + timedelta(days=400))
        await session.commit()
    queue = await review.service().queue(review.moderator, cursor=None)
    assert [(each.contribution.id, each.appealed) for each in queue.items] == [
        (contribution_id, True)
    ]
    read = await review.service().item(review.moderator, contribution_id)
    assert read.appeal is not None
    assert (read.appeal.explanation, read.appeal.decision_id) == (WHY, decision_id)
    assert read.evidence is not None
    preview = await review.service().preview(review.moderator, contribution_id)
    assert isinstance(preview.basis, Approvable)


# S25c-c20 (AC2): approved on appeal, the contribution is published as any approval publishes
# it; the appeal is reversed by that decision, and the mail says it answers the appeal.
async def test_an_appealed_refusal_approved_is_published_its_appeal_reversed_and_its_mail_says_so(
    review: Review,
) -> None:
    site = review.site
    await with_address(review)
    mailer = RecordingMailer()
    contribution_id, decision_id = await refused(review, notifier=notifier(review, mailer))
    await contributions(review).appeal(
        site.account, contribution_id, decision_id=decision_id, explanation=WHY
    )

    approved = await approve(review, contribution_id, notifier=notifier(review, mailer))

    assert approved.contribution.status is ContributionStatus.PUBLISHED
    assert approved.statement_id is not None
    assert await site.rows(
        "SELECT status, decided_at, outcome_id FROM appeal WHERE decision_id = :id",
        id=decision_id,
    ) == [("reversed", site.clock(), approved.action.id)]
    assert await site.rows(
        "SELECT actor_id, target_type, details FROM audit_event WHERE action = 'appeal.reversed'"
    ) == [
        (
            review.moderator.id,
            "appeal",
            {"decision_id": str(decision_id), "outcome_id": str(approved.action.id)},
        )
    ]
    refusal, answer = mailer.sent
    assert "Elle fait suite à la relecture de votre contribution." in refusal.body
    assert "Elle répond à votre recours." in answer.body
    assert "Décision : votre contribution est publiée" in answer.body
    assert "contester" not in answer.body  # an approval is not contested
    assert await site.rows(
        "SELECT visibility, verification_level FROM statement WHERE id = :id",
        id=approved.statement_id,
    ) == [("public", "human_verified")]


# S25c-c21: upheld on appeal, the refusal is final: the contribution stays refused, as decided
# the first time; the mail says the decision answers the appeal and is final on the site, and
# names the outside redress; no second appeal, of either decision.
async def test_a_refusal_upheld_on_appeal_is_final_and_its_mail_says_so(review: Review) -> None:
    site = review.site
    await with_address(review)
    mailer = RecordingMailer()
    contribution_id, decision_id = await refused(review, notifier=notifier(review, mailer))
    decided_at = (await site.contribution(contribution_id)).decided_at
    await contributions(review).appeal(
        site.account, contribution_id, decision_id=decision_id, explanation=WHY
    )
    site.clock.advance(days=2)

    upheld = await review.service(notifier=notifier(review, mailer)).reject(
        review.moderator, contribution_id, facts=REFUSAL_FACTS, ground=REFUSAL_GROUND
    )

    assert upheld.contribution.status is ContributionStatus.REJECTED
    assert (await site.contribution(contribution_id)).decided_at == decided_at
    assert await site.rows(
        "SELECT status, decided_at, outcome_id FROM appeal WHERE decision_id = :id",
        id=decision_id,
    ) == [("upheld", site.clock(), upheld.action.id)]
    assert await site.rows("SELECT details FROM audit_event WHERE action = 'appeal.upheld'") == [
        ({"decision_id": str(decision_id), "outcome_id": str(upheld.action.id)},)
    ]
    first, answer = mailer.sent
    assert "jusqu'au" in first.body
    assert "Elle répond à votre recours." in answer.body
    assert "définitive sur le site" in answer.body
    assert "règlement extrajudiciaire des\nlitiges" in answer.body
    assert "jusqu'au" not in answer.body
    view = await contributions(review).get(site.account, contribution_id)
    assert view.decision is not None
    assert (view.decision.id, view.decision.final, view.decision.appealable_until) == (
        upheld.action.id,
        True,
        None,
    )
    for shown, refusal in (
        (upheld.action.id, AppealRefusal.FINAL),
        (decision_id, AppealRefusal.CHANGED),
    ):
        with pytest.raises(AppealRefusedError) as again:
            await contributions(review).appeal(
                site.account, contribution_id, decision_id=shown, explanation=WHY
            )
        assert again.value.code is refusal
    assert len(await site.rows("SELECT id FROM appeal")) == 1


# S25c-c22 (AC2): a refused person, appealed, is proposed again: listed and flagged in the
# persons' list; accepted, the appeal is reversed by the acceptance, and its mail says so.
async def test_a_refused_person_appealed_is_proposed_again_and_its_acceptance_reverses_the_appeal(
    desk: Desk,
) -> None:
    proposal = await desk.proposed()
    service = desk.service(FakeDirectory(item()))
    refusal = await service.reject(
        desk.moderator, proposal, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )
    desk.clock.advance(hours=1)

    view = await desk.contributions().appeal(
        desk.contributor, proposal, decision_id=refusal.action.id, explanation=WHY
    )

    assert view.contribution.status is ContributionStatus.SUBMITTED
    listed = await service.queue(desk.moderator, cursor=None)
    assert [(each.contribution.id, each.appeal is not None) for each in listed.items] == [
        (proposal, True)
    ]
    read = await service.item(desk.moderator, proposal)
    assert read.appeal is not None
    assert read.appeal.explanation == WHY
    accepted = await service.accept(
        desk.moderator,
        proposal,
        qid=QID,
        display_name="Paule Exemple",
        kind=PersonKind.POLITICIAN,
        an_actor_ref=None,
        facts=PERSON_FACTS,
        ground=PERSON_GROUND,
    )
    assert accepted.contribution.status is ContributionStatus.PUBLISHED
    assert await desk.rows(
        "SELECT status, outcome_id FROM appeal WHERE decision_id = :id", id=refusal.action.id
    ) == [("reversed", accepted.action.id)]


async def backdated(owner_engine: Engine, decision_id: ModerationActionId, at: datetime) -> None:
    """The decision as if taken at ``at`` (the application role never changes a decision)."""
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE moderation_action SET created_at = :at WHERE id = :id"),
            {"at": at, "id": decision_id},
        )


# S25c-c23: an appeal is refused, and nothing written, when it comes after the last day, a second
# time, against an automatic refusal or an approval, or against a decision that is no longer the
# one in force. Until the end of the last day (UTC), it is accepted.
async def test_an_appeal_is_refused_late_twice_after_an_automatic_refusal_on_an_approval_or_against_another_decision(  # noqa: E501
    review: Review, owner_engine: Engine
) -> None:
    site = review.site
    now = site.clock()
    late, late_decision = await refused(review)
    await backdated(owner_engine, late_decision, now - timedelta(days=200))
    in_time, in_time_decision = await refused(review)
    # Six months before today, at noon: its last day is today, which ends at midnight UTC.
    await backdated(owner_engine, in_time_decision, datetime(2026, 6, 17, 12, tzinfo=UTC))
    automatic = await site.sent_before_s21("https://x.com/compte_fictif")  # refused at once
    approved_id = await review.held(PART)
    approved = await approve(review, approved_id)

    async def why(contribution_id: ContributionId, shown: ModerationActionId) -> AppealRefusal:
        with pytest.raises(AppealRefusedError) as refusal:
            await contributions(review).appeal(
                site.account, contribution_id, decision_id=shown, explanation=WHY
            )
        return refusal.value.code

    assert await why(late, late_decision) is AppealRefusal.TOO_LATE
    assert await why(approved_id, approved.action.id) is AppealRefusal.NOT_APPEALABLE
    assert await why(in_time, ModerationActionId(uuid7())) is AppealRefusal.CHANGED
    await site.worker(review.fetcher).run_once()
    assert (await site.contribution(automatic)).status == "auto_rejected", automatic
    assert await why(automatic, ModerationActionId(uuid7())) is AppealRefusal.NOT_APPEALABLE
    assert await site.rows("SELECT id FROM appeal") == []
    assert (await site.contribution(late)).status == "rejected"

    await contributions(review).appeal(
        site.account, in_time, decision_id=in_time_decision, explanation=WHY
    )
    assert await why(in_time, in_time_decision) is AppealRefusal.ALREADY_APPEALED
    assert len(await site.rows("SELECT id FROM appeal")) == 1


# S25c-c24: the tier of an account (ADR-0034 point 5) counts a refusal 90 days from its decision.
# An open appeal does not lift it, nor does an uphold start it again; a reversal lifts it.
async def test_an_open_appeal_neither_lifts_nor_extends_the_refusal_in_the_tier_and_a_reversal_lifts_it(  # noqa: E501
    review: Review,
) -> None:
    site = review.site

    async def last_refusal() -> datetime | None:
        async with site.uow() as uow:
            record = await uow.contributions.record_of(site.account)
        return record.last_refusal_at

    first, first_decision = await refused(review)
    decided_at = (await site.contribution(first)).decided_at
    await contributions(review).appeal(
        site.account, first, decision_id=first_decision, explanation=WHY
    )
    assert await last_refusal() == decided_at
    await approve(review, first)
    assert await last_refusal() is None

    second, second_decision = await refused(review, OUTSIDE)  # the first is published
    decided_at = (await site.contribution(second)).decided_at
    await contributions(review).appeal(
        site.account, second, decision_id=second_decision, explanation=WHY
    )
    site.clock.advance(days=80)
    await review.service().reject(
        review.moderator, second, facts=REFUSAL_FACTS, ground=REFUSAL_GROUND
    )
    assert await last_refusal() == decided_at
    async with site.uow() as uow:
        record = await uow.contributions.record_of(site.account)
    rule = TierRule(min_published=1)  # the first is published
    assert contributor_tier(record, now=site.clock(), rule=rule) is ContributorTier.NEW
    site.clock.advance(days=11)  # 91 days after the refusal, 11 after its uphold
    assert contributor_tier(record, now=site.clock(), rule=rule) is ContributorTier.REGULAR


# S25c-c25: an appeal is a change of the account's contributions (ADR-0033 point 8): it holds the
# account first. Sent while the account is deleted, it waits, then writes nothing (signed out);
# two at once, the second waits and finds the decision appealed; one sent while a moderator
# decides the reopened contribution waits, and finds another decision in force.
async def test_an_appeal_and_a_decision_hold_the_account_first(review: Review) -> None:
    site = review.site
    contribution_id, decision_id = await refused(review)

    def appeal(uow_factory: Any = None) -> Any:
        return Contributions(
            uow_factory or site.uow, max_quote_chars=3000, clock=site.clock
        ).appeal(site.account, contribution_id, decision_id=decision_id, explanation=WHY)

    appealing_uow, reached, go = paused(site.session_factory)
    first = asyncio.create_task(appeal(appealing_uow))
    await reached.wait()
    second = asyncio.create_task(appeal())
    await waiting_for_the_account(site.session_factory, 1)
    go.set()
    sent, again = await asyncio.wait_for(
        asyncio.gather(first, second, return_exceptions=True), timeout=30
    )
    assert not isinstance(sent, BaseException), sent
    assert isinstance(again, AppealRefusedError), again
    assert again.code is AppealRefusal.ALREADY_APPEALED

    approving_uow, reached, go = paused(site.session_factory)
    approving = asyncio.create_task(approve(review, contribution_id, uow_factory=approving_uow))
    await reached.wait()
    late = asyncio.create_task(appeal())
    await waiting_for_the_account(site.session_factory, 1)
    go.set()
    approved, changed = await asyncio.wait_for(
        asyncio.gather(approving, late, return_exceptions=True), timeout=30
    )
    assert not isinstance(approved, BaseException), approved
    assert isinstance(changed, AppealRefusedError), changed
    assert changed.code is AppealRefusal.CHANGED

    other, other_decision = await refused(review, OUTSIDE)  # the first is published
    deleting_uow, reached, go = paused(site.session_factory)
    deletion = DeleteAccount(deleting_uow, secret="secret-des-tests", clock=site.clock)
    deleting = asyncio.create_task(deletion.run(site.account.id, by=site.account.id))
    await reached.wait()
    gone = asyncio.create_task(
        contributions(review).appeal(
            site.account, other, decision_id=other_decision, explanation=WHY
        )
    )
    await waiting_for_the_account(site.session_factory, 1)
    go.set()
    deleted, signed_out = await asyncio.wait_for(
        asyncio.gather(deleting, gone, return_exceptions=True), timeout=30
    )
    assert not isinstance(deleted, BaseException), deleted
    assert isinstance(signed_out, AccountGoneError), signed_out
    assert await site.rows("SELECT id FROM appeal WHERE contribution_id = :id", id=other) == []
    assert (await site.contribution(other)).status == "rejected"


# S25c-c44: the deletion of an account withdraws its open appeals (by id, after the account
# lock, before its waiting contributions), and the next purge erases them: nothing an appellant
# wrote outlives the account.
async def test_deleting_the_account_withdraws_its_open_appeals_and_the_purge_erases_them(
    review: Review,
) -> None:
    site = review.site
    contribution_id, decision_id = await refused(review)
    view = await contributions(review).appeal(
        site.account, contribution_id, decision_id=decision_id, explanation=WHY
    )
    assert view.appeal is not None

    await DeleteAccount(site.uow, secret="secret-des-tests", clock=site.clock).run(
        site.account.id, by=site.account.id
    )

    assert await site.rows("SELECT status, decided_at IS NOT NULL, outcome_id FROM appeal") == [
        ("withdrawn", True, None)
    ]
    assert (await site.contribution(contribution_id)).status == "withdrawn"
    assert await site.rows(
        "SELECT action, actor_id, details FROM audit_event WHERE action = 'appeal.withdrawn'"
    ) == [("appeal.withdrawn", site.account.id, {"decision_id": str(decision_id)})]

    async with site.session_factory() as session:
        counts = await purge_expired(session)
        await session.commit()

    assert counts.appeals_deleted == 1
    assert await site.rows("SELECT id FROM appeal") == []
