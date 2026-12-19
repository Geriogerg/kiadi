# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator's decision on a contribution is mailed to its contributor (roadmap S25, AC1).

The mail leaves after the decision is committed, to the address of the account; the decision is
then marked as told. A mail server that does not take it leaves the decision to tell:
``NotifyPending`` (the daily job) sends it again. A decision whose facts were not written for its
author, an account without an address or deleted, is never told nor pending. Fictional
addresses; synthetic words of fictional persons.
"""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.application.accounts import DeleteAccount
from paroles.application.acknowledge_reports import PendingOutcome
from paroles.application.notify_decisions import DecisionNotifier, NotifyPending
from paroles.application.review_contributions import ReviewContributions
from paroles.domain.accounts import email_lookup_hash
from paroles.domain.enums import Attestation
from paroles.ports.mail import Mail

from .conftest import AUTH_SECRET, PII_KEY
from .test_review_contributions import (
    FACTS,
    GROUND,
    OUTSIDE,
    PAGE_PART,
    PART,
    REFUSED_FACTS,
    REFUSED_GROUND,
    Review,
)
from .test_verify_contributions import Site

pytestmark = pytest.mark.integration

ADDRESS = "camille@example.org"
SITE_URL = "https://paroles.example"


@pytest.fixture
async def review(session_factory: async_sessionmaker[AsyncSession], tmp_path: Path) -> Review:
    return await Review(await Site(session_factory, tmp_path / "snapshots").open()).open()


async def with_address(review: Review) -> None:
    async with review.site.uow() as uow:
        await uow.users.set_address(
            review.site.account.id,
            email_hash=email_lookup_hash(ADDRESS, key=AUTH_SECRET),
            email_encrypted=FernetCipher(PII_KEY).encrypt(ADDRESS),
        )
        await uow.commit()


class Told:
    """The notifier of a test, its mail server and what it logged."""

    def __init__(self, review: Review, *, failing: bool = False) -> None:
        self.review = review
        self.mailer = RecordingMailer(failing=failing)
        self.logged: list[tuple[str, dict[str, Any]]] = []
        self.notifier = DecisionNotifier(
            review.site.uow,
            FernetCipher(PII_KEY),
            self.mailer,
            site_url=SITE_URL,
            clock=review.site.clock,
            log=lambda event, **fields: self.logged.append((event, fields)),
        )
        self.service: ReviewContributions = review.service(notifier=self.notifier)

    def pending(self) -> NotifyPending:
        return NotifyPending(self.review.site.uow, self.notifier)


async def decisions(review: Review) -> list[Any]:
    return await review.site.rows("SELECT * FROM moderation_action ORDER BY created_at, id")


# S25-a40 (AC1): each decision on a contribution is mailed to its contributor once committed,
# then marked as told, in the audit with its ID only.
async def test_each_decision_is_mailed_to_its_contributor_and_marked(review: Review) -> None:
    site = review.site
    await with_address(review)
    part = await review.held(PART)
    outside = await review.held(OUTSIDE)
    told = Told(review)

    approved = await told.service.approve(
        review.moderator,
        part,
        facts=FACTS,
        ground=GROUND,
        expected_text=PAGE_PART,
        attestations=frozenset(),
    )
    refused = await told.service.reject(
        review.moderator, outside, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    first, second = told.mailer.sent
    assert (first.to, second.to) == (ADDRESS, ADDRESS)
    assert first.subject == f"Décision de modération (référence {approved.action.id})"
    assert f"{SITE_URL}/parole/{approved.statement_id}\n" in first.body
    assert FACTS in first.body
    assert second.subject == f"Décision de modération (référence {refused.action.id})"
    assert REFUSED_FACTS in second.body
    assert all(row.notified_at == site.clock() for row in await decisions(review))
    told_rows = await site.rows(
        "SELECT target_type, target_id, details FROM audit_event"
        " WHERE action = 'moderation.notified' ORDER BY created_at, id"
    )
    assert [(row.target_type, row.target_id) for row in told_rows] == [
        ("moderation_action", approved.action.id),
        ("moderation_action", refused.action.id),
    ]
    assert all(ADDRESS not in str(row.details) for row in told_rows)
    assert await told.pending().run() == PendingOutcome(sent=0, failed=0)  # nothing left to tell


# S25-a41: an account without an address is not told, nor the author of a statement S15
# moderated (facts not written for them), nor an account deleted before its mail could leave:
# none of them is pending.
async def test_no_address_or_no_facts_for_the_author_means_no_mail_and_never_pending(
    review: Review,
) -> None:
    site = review.site
    part = await review.held(PART)
    outside = await review.held(OUTSIDE)
    told = Told(review)

    approved = await told.service.approve(
        review.moderator,
        part,
        facts=FACTS,
        ground=GROUND,
        expected_text=PAGE_PART,
        attestations=frozenset(),
    )
    assert approved.statement_id is not None
    await review.hidden(approved.statement_id)  # S15: facts not written for the author

    assert told.mailer.sent == []
    assert all(row.notified_at is None for row in await decisions(review))
    assert await told.pending().run() == PendingOutcome(sent=0, failed=0)

    await with_address(review)
    told.mailer.failing = True
    await told.service.reject(review.moderator, outside, facts=REFUSED_FACTS, ground=REFUSED_GROUND)
    deletion = DeleteAccount(site.uow, secret=AUTH_SECRET, clock=site.clock)
    await deletion.run(site.account.id, by=site.account.id)
    told.mailer.failing = False

    assert await told.pending().run() == PendingOutcome(sent=0, failed=0)
    assert told.mailer.sent == []
    assert all(row.notified_at is None for row in await decisions(review))


# S25-a42: a mail server that does not take the mail leaves the decision to tell, logged with
# its ID only; the daily job sends it again, once.
async def test_a_failed_mail_is_sent_again_by_notify_pending(review: Review) -> None:
    site = review.site
    await with_address(review)
    part = await review.held(PART)
    told = Told(review, failing=True)

    approved = await told.service.approve(
        review.moderator,
        part,
        facts=FACTS,
        ground=GROUND,
        expected_text=PAGE_PART,
        attestations=frozenset({Attestation.PERSONS_WORDS}),
    )

    assert (await site.contribution(part)).status == "published"  # decided all the same
    [row] = await decisions(review)
    assert row.notified_at is None
    assert told.logged == [("decision_not_told", {"decision": str(approved.action.id)})]
    told.mailer.failing = False

    assert await told.pending().run() == PendingOutcome(sent=1, failed=0)
    assert await told.pending().run() == PendingOutcome(sent=0, failed=0)
    [mail] = told.mailer.sent
    assert mail.subject == f"Décision de modération (référence {approved.action.id})"
    [row] = await decisions(review)
    assert row.notified_at is not None


class TellingTwice(RecordingMailer):
    """A mail server that, while it takes the first mail, lets the daily job run: the decision
    is then told by two at once."""

    def __init__(self) -> None:
        super().__init__()
        self.during: PendingOutcome | None = None
        self.job: NotifyPending | None = None

    async def send(self, mail: Mail) -> None:
        if self.job is not None and self.during is None:
            self.during = PendingOutcome(sent=-1, failed=-1)  # set before: the job sends again
            # Bounded: a teller that waited for the other one would hang the test.
            self.during = await asyncio.wait_for(self.job.run(), timeout=10)
        await super().send(mail)


# S25 (schema review): the mail of a decision leaves once, even when the daily job runs while
# the mail sent after the decision is still on its way.
async def test_a_decision_told_by_two_at_once_is_mailed_once(review: Review) -> None:
    await with_address(review)
    part = await review.held(PART)
    told = Told(review, failing=True)
    approved = await told.service.approve(
        review.moderator,
        part,
        facts=FACTS,
        ground=GROUND,
        expected_text=PAGE_PART,
        attestations=frozenset(),
    )
    mailer = TellingTwice()
    notifier = DecisionNotifier(
        review.site.uow, FernetCipher(PII_KEY), mailer, site_url=SITE_URL, clock=review.site.clock
    )
    mailer.job = NotifyPending(review.site.uow, notifier)

    assert await notifier.notify(approved.action.id) == "sent"

    assert mailer.during == PendingOutcome(sent=0, failed=0)
    assert len(mailer.sent) == 1
    [row] = await decisions(review)
    assert row.notified_at is not None
    told_rows = await review.site.rows(
        "SELECT id FROM audit_event WHERE action = 'moderation.notified'"
    )
    assert len(told_rows) == 1
