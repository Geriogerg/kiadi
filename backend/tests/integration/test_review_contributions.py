# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the contributions the checks held (roadmap S25, ADR-0036).

The contributions are held by the worker itself, on fictional pages (``test_verify_contributions``):
the queue lists them, a moderator reads each with its checks and the copy of its source, and
approves or refuses it with its reasons. As the application role; synthetic words of fictional
persons.
"""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.kept_copies import SnapshotCopies
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.entry_writer import EntryWriter
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.review_contributions import ReviewContributions
from paroles.domain.entities import AppUser, Contribution
from paroles.domain.enums import (
    Attestation,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    ModerationActionKind,
    UserKind,
    Visibility,
)
from paroles.domain.errors import CopyMissingError, ModerationRefusedError, NotFoundError
from paroles.domain.ids import ContributionId, StatementId, UserId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.review import Approvable

from .test_verify_contributions import (
    ENGINE_VERSION,
    KNOWN,
    MEDIA,
    NOW,
    ON_THE_PAGE,
    TYPED,
    X_PLATFORM,
    FakeFetcher,
    Site,
    article,
    received,
)

pytestmark = pytest.mark.integration

# Found on the page, but held: part of a sentence. Typed with a straight apostrophe; the page
# writes a curly one.
PART = "nous ouvrirons douze classes l'an prochain"
PAGE_PART = "Nous ouvrirons douze classes l\N{RIGHT SINGLE QUOTATION MARK}an prochain"
OUTSIDE = "La présidente a tranché devant les élus."  # the journalist's words, outside quotes


class Review:
    """A site with a moderator, the worker that holds contributions, and the review."""

    def __init__(self, site: Site) -> None:
        self.site = site
        self.moderator = AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="modo-exemple",
            created_at=NOW,
            roles=("moderator",),
        )
        self.fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})

    async def open(self) -> "Review":
        async with self.site.uow() as uow:
            await uow.users.add(self.moderator)
            await uow.commit()
        return self

    def service(self) -> ReviewContributions:
        return ReviewContributions(
            self.site.uow,
            copies=SnapshotCopies(FileSnapshotStore(self.site.folder)),
            reader=InProcessReader(),
            publishers=RegisteredPublishers((MEDIA, X_PLATFORM)),
            writer=EntryWriter(
                publishers={publisher.domain: publisher for publisher in (MEDIA, X_PLATFORM)}
            ),
            engine_version=ENGINE_VERSION,
            clock=self.site.clock,
        )

    async def held(self, said: str = PART, *, account: AppUser | None = None) -> ContributionId:
        """A contribution the worker held for review."""
        contribution_id = await self.site.submit(KNOWN, said, account=account)
        await self.site.worker(self.fetcher).run_once()
        row = await self.site.contribution(contribution_id)
        assert row.status == "awaiting_review", row
        self.site.clock.advance(minutes=1)
        return contribution_id

    async def published(self, said: str = TYPED) -> StatementId:
        """Words the worker published, as a statement of the site's person."""
        contribution_id = await self.site.submit(KNOWN, said)
        await self.site.worker(self.fetcher).run_once()
        statement = await self.site.one(
            "SELECT id FROM statement WHERE contribution_id = :id", id=contribution_id
        )
        self.site.clock.advance(minutes=1)
        return StatementId(statement.id)

    async def hidden(self, statement_id: StatementId) -> None:
        await ModerateStatement(self.site.uow).run(
            statement_id,
            ModerationActionKind.HIDE,
            facts="Des faits inventés pour le test.",
            ground="Un motif inventé pour le test.",
            moderator_handle=self.moderator.handle,
        )


@pytest.fixture
async def review(session_factory: async_sessionmaker[AsyncSession], tmp_path: Path) -> Review:
    return await Review(await Site(session_factory, tmp_path / "snapshots").open()).open()


# S25-a22: the queue lists the proposals of persons the checks held, oldest first, page by page;
# it counts what it does not show (held import items: S37). Only a moderator reads it.
async def test_the_queue_lists_held_contributions_by_age_and_counts_what_it_does_not_show(
    review: Review,
) -> None:
    site = review.site
    first = await review.held(PART)
    second = await review.held(OUTSIDE)
    other = await site.add_account("dominique")
    third = await review.held("Elle a quitté la salle.", account=other)
    published = await site.submit(
        KNOWN, "Nous ouvrirons douze classes l'an prochain dans le canton."
    )
    await site.worker(review.fetcher).run_once()
    waiting = await site.submit(KNOWN, "Mots qui attendent encore leurs vérifications.")
    async with site.uow() as uow:
        bot = await uow.users.get_by_handle("bot:an")
        assert bot is not None
        await uow.contributions.add(
            Contribution(
                id=ContributionId(uuid7()),
                contributor_id=bot.id,
                kind=ContributionKind.ADD_STATEMENT,
                payload={"held": "an item of an import, reviewed with its batch (S37)"},
                created_at=site.clock(),
                status=ContributionStatus.AWAITING_REVIEW,
            )
        )
        await uow.commit()
    service = review.service()

    page = await service.queue(review.moderator, cursor=None, limit=2)
    rest = await service.queue(review.moderator, cursor=page.next_cursor, limit=2)

    assert [item.contribution.id for item in page.items] == [first, second]
    assert [item.contribution.id for item in rest.items] == [third]
    assert rest.next_cursor is None
    assert {published, waiting}.isdisjoint(
        item.contribution.id for item in (*page.items, *rest.items)
    )
    assert (page.held_imports, page.waiting_replies) == (1, 0)
    [held_part, held_outside] = page.items
    assert (held_part.person.display_name, held_part.contributor_handle) == (
        site.person.display_name,
        "camille-temoin",
    )
    assert held_part.held_for == ("partial_sentence",)
    assert held_outside.held_for == ("outside_quotation_marks",)
    assert held_part.account_deleted is False
    with pytest.raises(ModerationRefusedError):
        await service.queue(site.account, cursor=None)  # a person's account
    async with site.uow() as uow:
        await uow.users.anonymize(replace(review.moderator, deleted_at=NOW + timedelta(days=1)))
        await uow.commit()
    with pytest.raises(ModerationRefusedError):
        await service.queue(review.moderator, cursor=None)


# S25-a23: a moderator reads a held contribution as it was sent, with every check of its last
# decision (internal codes and details too), the statements it overlaps (hidden ones too), the
# copy its checks read, and the decisions already taken on it.
async def test_the_item_shows_every_check_its_overlaps_and_its_copy(review: Review) -> None:
    site = review.site
    hidden = await review.published()
    await review.hidden(hidden)
    contribution_id = await review.held(PART)
    service = review.service()

    item = await service.item(review.moderator, contribution_id)

    assert item.contribution.id == contribution_id
    assert item.entry.text == PART  # as it was sent
    assert item.person is not None
    assert item.person.id == site.person.id
    assert (item.contributor_handle, item.account_deleted) == ("camille-temoin", False)
    found = {check.kind: check for check in item.checks}
    assert (found[CheckKind.TEXT_MATCH].result, found[CheckKind.TEXT_MATCH].code) == (
        CheckResult.NEEDS_REVIEW,
        "partial_sentence",
    )
    duplicate = found[CheckKind.DUPLICATE]
    assert (duplicate.result, duplicate.code) == (CheckResult.NEEDS_REVIEW, "overlap")
    assert duplicate.details["reasons"] == ["moderated_overlap"]
    [overlapped] = item.overlaps
    assert (overlapped.id, overlapped.visibility, overlapped.text) == (
        hidden,
        Visibility.HIDDEN_MODERATED,
        ON_THE_PAGE,
    )
    assert item.evidence is not None
    assert item.evidence.final_url == KNOWN
    assert (site.folder / item.evidence.storage_key).exists()
    assert item.decisions == ()
    with pytest.raises(NotFoundError):
        await service.item(review.moderator, ContributionId(uuid7()))
    with pytest.raises(ModerationRefusedError):
        await service.item(site.account, contribution_id)


# S25-a24: a preview runs the checks again on the kept copy, never on the page as it is today:
# what they find, the copy as they read it, and what an approval would publish. Nothing is
# stored.
async def test_a_preview_shows_the_whole_copy_and_the_words_an_approval_would_publish(
    review: Review,
) -> None:
    site = review.site
    part = await review.held(PART)
    outside = await review.held(OUTSIDE)
    review.fetcher.answers[KNOWN] = received(KNOWN, article("Des mots changés depuis."))
    service = review.service()
    before = await site.rows("SELECT * FROM verification_check ORDER BY id")

    of_part = await service.preview(review.moderator, part)
    of_outside = await service.preview(review.moderator, outside)

    assert of_part.basis == Approvable(text=PAGE_PART, from_page=True, needs=frozenset())
    assert of_outside.basis == Approvable(
        text=OUTSIDE, from_page=True, needs=frozenset({Attestation.PERSONS_WORDS})
    )
    found = {finding.kind: (finding.result, finding.code) for finding in of_part.findings}
    assert found[CheckKind.TEXT_MATCH] == (CheckResult.NEEDS_REVIEW, "partial_sentence")
    assert found[CheckKind.PUBLIC_FIGURE] == (CheckResult.PASS, "active_person")
    assert found[CheckKind.DUPLICATE] == (CheckResult.PASS, "no_duplicate")
    assert any(ON_THE_PAGE in paragraph for paragraph in of_part.page)
    assert not any("changés" in paragraph for paragraph in of_part.page)  # the copy, not today
    assert review.fetcher.calls == [KNOWN, KNOWN]  # the worker's two readings, none since
    assert await site.rows("SELECT * FROM verification_check ORDER BY id") == before
    assert (await site.contribution(part)).status == "awaiting_review"

    evidence = await site.one("SELECT storage_key FROM contribution_evidence LIMIT 1")
    (site.folder / evidence.storage_key).unlink()  # purged meanwhile
    with pytest.raises(CopyMissingError):
        await service.preview(review.moderator, part)
