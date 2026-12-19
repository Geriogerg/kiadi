# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides on the contributions the checks held (roadmap S25, ADR-0036).

The contributions are held by the worker itself, on fictional pages (``test_verify_contributions``):
the queue lists them, a moderator reads each with its checks and the copy of its source, and
approves or refuses it with its reasons. As the application role; synthetic words of fictional
persons.
"""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.retention import purge_snapshot_rows
from paroles.adapters.kept_copies import SnapshotCopies
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.entry_writer import EntryWriter
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.review_contributions import ReviewContributions
from paroles.domain.contribution_entry import MediaSpan
from paroles.domain.entities import AppUser, Contribution
from paroles.domain.enums import (
    Attestation,
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    ModerationActionKind,
    SourceKind,
    UserKind,
    Visibility,
)
from paroles.domain.errors import (
    AccountGoneError,
    AttestationMissingError,
    ChangedSincePreviewError,
    CopyMissingError,
    InvalidTransition,
    ModerationRefusedError,
    NotApprovableError,
    NotFoundError,
)
from paroles.domain.ids import ContributionId, StatementId, UserId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.review import Approvable, ApprovalRefusal, NotApprovable
from paroles.domain.verification_queue import ContributionEvidence
from paroles.ports.fetch import FetchedPage
from paroles.ports.repositories import UnitOfWork
from paroles.ports.snapshots import KeptCopies
from paroles.ports.tweets import Tweet, TweetUnavailable

from .conftest import paused, waiting_for_the_account
from .test_verify_contributions import (
    ACCOUNT,
    ENGINE_VERSION,
    KNOWN,
    MEDIA,
    NOW,
    ON_THE_PAGE,
    TITLE,
    TWEET_ID,
    TYPED,
    X_PLATFORM,
    FakeFetcher,
    FakeTweets,
    Site,
    article,
    received,
    submit_tweet,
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

    def copies(self) -> SnapshotCopies:
        return SnapshotCopies(FileSnapshotStore(self.site.folder))

    def service(
        self,
        copies: KeptCopies | None = None,
        *,
        uow_factory: Callable[[], UnitOfWork] | None = None,
        notifier: DecisionNotifier | None = None,
    ) -> ReviewContributions:
        return ReviewContributions(
            self.site.uow if uow_factory is None else uow_factory,
            copies=self.copies() if copies is None else copies,
            reader=InProcessReader(),
            publishers=RegisteredPublishers((MEDIA, X_PLATFORM)),
            writer=EntryWriter(
                publishers={publisher.domain: publisher for publisher in (MEDIA, X_PLATFORM)}
            ),
            engine_version=ENGINE_VERSION,
            clock=self.site.clock,
            notifier=notifier,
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

    async def hidden(
        self, statement_id: StatementId, action: ModerationActionKind = ModerationActionKind.HIDE
    ) -> None:
        await ModerateStatement(self.site.uow).run(
            statement_id,
            action,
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


# Review of S25a: words held first because the page cuts them are also outside quotation
# marks: the queue names both reasons, and an approval needs the moderator's attestation.
async def test_a_cut_quote_outside_quotation_marks_is_held_for_both_reasons(
    review: Review,
) -> None:
    cut = article().replace("La présidente a tranché devant", "La présidente a tranché […] devant")
    review.fetcher.answers[KNOWN] = received(KNOWN, cut)
    held = await review.held(OUTSIDE)
    service = review.service()

    (item,) = (await service.queue(review.moderator, cursor=None, limit=5)).items
    preview = await service.preview(review.moderator, held)

    assert item.held_for == ("elided", "outside_quotation_marks")
    assert preview.basis == Approvable(
        text="La présidente a tranché […] devant les élus.",
        from_page=True,
        needs=frozenset({Attestation.PERSONS_WORDS}),
    )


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
    # Review of S25a: a copy gone is no conflict to reload, but a reading with nothing to
    # approve: what the checks found then, and only a refusal is left.
    gone = await service.preview(review.moderator, part)
    assert gone.basis == NotApprovable(ApprovalRefusal.COPY_GONE)
    assert gone.page == ()
    found = {finding.kind: (finding.result, finding.code) for finding in gone.findings}
    assert found[CheckKind.TEXT_MATCH] == (CheckResult.NEEDS_REVIEW, "partial_sentence")
    assert found[CheckKind.DUPLICATE] == (CheckResult.PASS, "no_duplicate")
    assert review.fetcher.calls == [KNOWN, KNOWN]


FACTS = "Les mots sont sur la copie de la page, dans une phrase de la personne."
GROUND = "Règles de contribution, point 2 : des mots de la personne, sourcés."


# S25-a25 (AC3): a moderator approves a held contribution: the page's own characters are
# published as a checked contribution publishes them (its source, its publisher, a reference
# to its copy, its passages), human verified, in the name of its contributor; the checks run
# again are stored; the decision keeps both reasons and what the moderator attested.
async def test_an_approved_contribution_is_published_with_the_pages_words_like_a_checked_one(
    review: Review,
) -> None:
    site = review.site
    part = await review.held(PART)
    outside = await review.held(OUTSIDE)
    service = review.service()
    site.clock.advance(hours=1)
    decided_at = site.clock()

    approved = await service.approve(
        review.moderator,
        part,
        facts=FACTS,
        ground=GROUND,
        expected_text=PAGE_PART,
        attestations=frozenset(),
    )
    with pytest.raises(AttestationMissingError):
        await service.approve(
            review.moderator,
            outside,
            facts=FACTS,
            ground=GROUND,
            expected_text=OUTSIDE,
            attestations=frozenset(),
        )
    await service.approve(
        review.moderator,
        outside,
        facts=FACTS,
        ground=GROUND,
        expected_text=OUTSIDE,
        attestations=frozenset({Attestation.PERSONS_WORDS}),
    )

    contribution = await site.contribution(part)
    assert (contribution.status, contribution.decided_at, contribution.decision_reason) == (
        "published",
        decided_at,
        "approved by the moderation",
    )
    statement = await site.one("SELECT * FROM statement WHERE contribution_id = :id", id=part)
    assert approved.statement_id == statement.id
    assert (statement.text, statement.verification_level, statement.visibility) == (
        PAGE_PART,
        "human_verified",
        "public",
    )
    assert (statement.layer, statement.contributor_id) == ("community", site.account.id)
    source = await site.one("SELECT * FROM source WHERE id = :id", id=statement.source_id)
    assert (source.canonical_url, source.title) == (KNOWN, TITLE)
    archive = await site.one(
        "SELECT * FROM source_archive WHERE source_id = :id", id=statement.source_id
    )
    evidence = await site.one(
        "SELECT * FROM contribution_evidence WHERE contribution_id = :id", id=part
    )
    assert (archive.storage_key, archive.sha256) == (evidence.storage_key, evidence.sha256)
    assert await site.rows("SELECT id FROM passage WHERE statement_id = :id", id=statement.id)
    [revision] = await site.rows(
        "SELECT reason, author_id FROM revision WHERE entity_type = 'statement'"
        " AND entity_id = :id",
        id=statement.id,
    )
    assert (revision.reason, revision.author_id) == (
        "approved by the moderation",
        site.account.id,
    )
    rerun = await site.rows(
        "SELECT kind, result FROM verification_check WHERE contribution_id = :id"
        " AND created_at = :at",
        id=part,
        at=decided_at,
    )
    assert ("text_match", "needs_review") in {(row.kind, row.result) for row in rerun}
    [decision] = await site.rows(
        "SELECT * FROM moderation_action WHERE target_type = 'contribution' AND target_id = :id",
        id=part,
    )
    assert (decision.action, decision.decided_by, decision.automated) == (
        "approve",
        review.moderator.id,
        False,
    )
    assert (decision.facts_and_circumstances, decision.legal_or_policy_ground) == (FACTS, GROUND)
    assert (decision.sent_to_author, decision.attestations) == (True, [])
    [moved] = await site.rows(
        "SELECT actor_id, details FROM audit_event WHERE action = 'contribution.published'"
        " AND target_id = :id",
        id=part,
    )
    assert (moved.actor_id, moved.details) == (
        review.moderator.id,
        {"from": "awaiting_review", "to": "published"},
    )
    other = await site.one("SELECT * FROM statement WHERE contribution_id = :id", id=outside)
    assert other.text == OUTSIDE
    [attested] = await site.rows(
        "SELECT attestations FROM moderation_action WHERE target_id = :id", id=outside
    )
    assert attested.attestations == ["persons_words"]


# S25-a26, a27 (AC3): words that overlap a statement moderation hid, or removed for a legal
# reason, since the preview are never published: the approval runs the duplicate check again,
# under the decision's locks.
@pytest.mark.parametrize(
    ("action", "refusal"),
    [
        (ModerationActionKind.REMOVE_LEGAL, "removed_legal"),
        (ModerationActionKind.HIDE, "moderated"),
    ],
)
async def test_an_approval_overlapping_a_moderated_statement_is_refused(
    review: Review, action: ModerationActionKind, refusal: str
) -> None:
    site = review.site
    part = await review.held(PART)
    service = review.service()
    preview = await service.preview(review.moderator, part)
    assert isinstance(preview.basis, Approvable)
    overlapping = await review.published()
    await review.hidden(overlapping, action)

    with pytest.raises(NotApprovableError) as refused:
        await service.approve(
            review.moderator,
            part,
            facts=FACTS,
            ground=GROUND,
            expected_text=preview.basis.text,
            attestations=frozenset(),
        )

    assert refused.value.code == refusal
    assert (await site.contribution(part)).status == "awaiting_review"
    assert not await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=part)
    assert not await site.rows(
        "SELECT id FROM moderation_action WHERE target_type = 'contribution'"
    )


# S25-a28: an approval publishes the words its moderator read in the preview, or nothing.
async def test_an_approval_of_other_words_than_the_previews_is_a_conflict(
    review: Review,
) -> None:
    site = review.site
    part = await review.held(PART)

    with pytest.raises(ChangedSincePreviewError):
        await review.service().approve(
            review.moderator,
            part,
            facts=FACTS,
            ground=GROUND,
            expected_text=PART,  # the words as typed: the copy's are published
            attestations=frozenset(),
        )

    assert (await site.contribution(part)).status == "awaiting_review"
    assert not await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=part)
    assert not await site.rows("SELECT id FROM moderation_action")


# Review of S25a: X answered without the embed of a tweet; its answer is the copy, without
# words: no approval, as for a source that could not be read (not "words that differ").
async def test_a_tweet_x_does_not_show_cannot_be_approved(review: Review) -> None:
    site = review.site
    await site.x_accounts(checked=(ACCOUNT,))
    answer = b'{"author_url": "https://twitter.com/compte_fictif", "html": "<p>x</p>"}'
    held = await submit_tweet(site)
    tweets = FakeTweets({TWEET_ID: TweetUnavailable("no_embed", answer=answer, read_at=NOW)})
    await site.worker(FakeFetcher(), tweets=tweets).run_once()
    assert (await site.contribution(held)).status == "awaiting_review"

    preview = await review.service().preview(review.moderator, held)

    assert preview.basis == NotApprovable(ApprovalRefusal.UNREACHABLE)


# Review of S25a: only a person's proposal of a statement is decided here. A held item of an
# import (S37) and a proposed person (S25b) are not found: not read, not previewed, not decided.
async def test_only_a_persons_proposal_of_a_statement_is_reviewed_here(review: Review) -> None:
    site = review.site
    async with site.uow() as uow:
        bot = await uow.users.get_by_handle("bot:an")
        assert bot is not None
        others = (
            Contribution(
                id=ContributionId(uuid7()),
                contributor_id=bot.id,
                kind=ContributionKind.ADD_STATEMENT,
                payload={"held": "an item of an import, reviewed with its batch (S37)"},
                created_at=site.clock(),
                status=ContributionStatus.AWAITING_REVIEW,
            ),
            Contribution(
                id=ContributionId(uuid7()),
                contributor_id=site.account.id,
                kind=ContributionKind.ADD_PERSON,
                payload={"held": "a person proposed, reviewed in S25b"},
                created_at=site.clock(),
                status=ContributionStatus.AWAITING_REVIEW,
            ),
        )
        for other in others:
            await uow.contributions.add(other)
        await uow.commit()
    service = review.service()

    for other in others:
        with pytest.raises(NotFoundError):
            await service.item(review.moderator, other.id)
        with pytest.raises(NotFoundError):
            await service.preview(review.moderator, other.id)
        with pytest.raises(NotFoundError):
            await service.approve(
                review.moderator,
                other.id,
                facts=FACTS,
                ground=GROUND,
                expected_text=TYPED,
                attestations=frozenset(),
            )
        with pytest.raises(NotFoundError):
            await service.reject(review.moderator, other.id, facts=FACTS, ground=GROUND)
        assert (await site.contribution(other.id)).status == "awaiting_review"
    assert not await site.rows("SELECT id FROM moderation_action")


class PurgedOnceRead:
    """The kept copies, whose rows the purge deletes once a page is read: between the reading
    of an approval and its decision."""

    def __init__(self, copies: KeptCopies, purge: Callable[[], None]) -> None:
        self._copies = copies
        self._purge = purge

    def page(self, evidence: ContributionEvidence) -> FetchedPage:
        page = self._copies.page(evidence)
        self._purge()
        return page

    def tweet(self, evidence: ContributionEvidence, *, status_id: str) -> Tweet | TweetUnavailable:
        return self._copies.tweet(evidence, status_id=status_id)


# S25-a29: an approval rests on the copy its checks read. The purge leaves the copy of a
# contribution a decision holds; one purged before the decision holds it, or whose file is
# gone, refuses the approval, and nothing is written.
async def test_an_approval_needs_the_copy_its_checks_read(review: Review) -> None:
    site = review.site
    part = await review.held(PART)
    later = site.clock() + timedelta(days=1)  # every copy is older: the purge takes them all

    async def purge() -> None:
        async with site.session_factory() as session:
            await purge_snapshot_rows(session, before=later)
            await session.commit()

    async with site.uow() as uow:  # a decision holds the contribution
        await uow.users.hold(site.account.id)
        assert await uow.contributions.lock_for_contributor(part, site.account.id)
        await purge()
    assert await site.rows(
        "SELECT * FROM contribution_evidence WHERE contribution_id = :id", id=part
    )

    loop = asyncio.get_running_loop()
    purged = PurgedOnceRead(
        review.copies(), lambda: asyncio.run_coroutine_threadsafe(purge(), loop).result()
    )
    with pytest.raises(CopyMissingError):
        await review.service(purged).approve(
            review.moderator,
            part,
            facts=FACTS,
            ground=GROUND,
            expected_text=PAGE_PART,
            attestations=frozenset(),
        )
    assert (await site.contribution(part)).status == "awaiting_review"
    assert not await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=part)
    assert not await site.rows("SELECT id FROM moderation_action")

    other = await review.held(OUTSIDE)
    evidence = await site.one(
        "SELECT storage_key FROM contribution_evidence WHERE contribution_id = :id", id=other
    )
    (site.folder / evidence.storage_key).unlink()  # its file removed by hand
    with pytest.raises(CopyMissingError):
        await review.service().approve(
            review.moderator,
            other,
            facts=FACTS,
            ground=GROUND,
            expected_text=OUTSIDE,
            attestations=frozenset({Attestation.PERSONS_WORDS}),
        )
    assert (await site.contribution(other)).status == "awaiting_review"


# S25-a30 (AC3): an audio or a video is never read; its moderator listens at its moment and
# attests it: the contributor's words are published, with their moment, and no copy.
@pytest.mark.parametrize("kind", [SourceKind.VIDEO, SourceKind.AUDIO])
async def test_an_audio_or_video_is_approved_with_the_contributors_words_once_heard(
    review: Review, kind: SourceKind
) -> None:
    site = review.site
    held = await site.submit(
        "https://videos-fictives.fr/emission/42",
        TYPED,
        kind=kind,
        timestamp=MediaSpan(61_000, 75_000),
    )
    await site.worker(FakeFetcher()).run_once()
    service = review.service()

    preview = await service.preview(review.moderator, held)

    both = frozenset({Attestation.READ_AT_SOURCE, Attestation.PERSONS_WORDS})
    assert preview.basis == Approvable(text=TYPED, from_page=False, needs=both)
    assert preview.page == ()
    for missing in (frozenset(), frozenset({Attestation.READ_AT_SOURCE})):
        with pytest.raises(AttestationMissingError):
            await service.approve(
                review.moderator,
                held,
                facts=FACTS,
                ground=GROUND,
                expected_text=TYPED,
                attestations=missing,
            )
    await service.approve(
        review.moderator,
        held,
        facts=FACTS,
        ground=GROUND,
        expected_text=TYPED,
        attestations=both,
    )
    statement = await site.one("SELECT * FROM statement WHERE contribution_id = :id", id=held)
    assert (statement.text, statement.start_ms, statement.end_ms) == (TYPED, 61_000, 75_000)
    assert (statement.verification_level, statement.visibility) == ("human_verified", "public")
    assert not await site.rows(
        "SELECT id FROM source_archive WHERE source_id = :id", id=statement.source_id
    )
    decision = await site.one("SELECT attestations FROM moderation_action")
    assert decision.attestations == ["persons_words", "read_at_source"]


REFUSED_FACTS = "Les mots envoyés ne sont pas ceux de la page : une autre phrase y est écrite."
REFUSED_GROUND = "Règles de contribution, point 2 : les mots exacts de la personne."


# S25-a31 (AC3): a moderator refuses a held contribution with both reasons; its facts are
# written for its contributor. Nothing is published, and the refusal counts in the account's
# record as one by the checks does.
async def test_a_refused_contribution_is_closed_with_its_reasons_and_counts_in_the_record(
    review: Review,
) -> None:
    site = review.site
    part = await review.held(PART)
    service = review.service()
    site.clock.advance(hours=1)
    decided_at = site.clock()

    refused = await service.reject(
        review.moderator, part, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    assert refused.statement_id is None
    contribution = await site.contribution(part)
    assert (contribution.status, contribution.decided_at, contribution.decision_reason) == (
        "rejected",
        decided_at,
        "refused by the moderation",
    )
    assert not await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=part)
    decision = await site.one("SELECT * FROM moderation_action WHERE target_id = :id", id=part)
    assert (decision.action, decision.decided_by, decision.sent_to_author) == (
        "reject",
        review.moderator.id,
        True,
    )
    assert (decision.facts_and_circumstances, decision.legal_or_policy_ground) == (
        REFUSED_FACTS,
        REFUSED_GROUND,
    )
    assert decision.attestations == []
    moves = await site.rows(
        "SELECT action, actor_id, details FROM audit_event WHERE target_id = :id"
        " AND action IN ('contribution.rejected', 'moderation.reject')",
        id=part,
    )
    assert {(row.action, row.actor_id) for row in moves} == {
        ("contribution.rejected", review.moderator.id),
        ("moderation.reject", review.moderator.id),
    }
    async with site.uow() as uow:
        record = await uow.contributions.record_of(site.account)
    assert record.last_refusal_at == decided_at
    with pytest.raises(InvalidTransition):
        await service.reject(review.moderator, part, facts=REFUSED_FACTS, ground=REFUSED_GROUND)
    with pytest.raises(ModerationRefusedError):
        await service.reject(site.account, part, facts=REFUSED_FACTS, ground=REFUSED_GROUND)


# S25-a32: every decision reads the moderator's account again: one demoted since its preview
# decides nothing.
async def test_a_moderator_demoted_since_the_preview_decides_nothing(
    review: Review, owner_engine: Engine
) -> None:
    site = review.site
    part = await review.held(PART)
    service = review.service()
    preview = await service.preview(review.moderator, part)
    assert isinstance(preview.basis, Approvable)
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE app_user SET roles = '{}' WHERE id = :id"), {"id": review.moderator.id}
        )

    with pytest.raises(ModerationRefusedError):
        await service.approve(
            review.moderator,
            part,
            facts=FACTS,
            ground=GROUND,
            expected_text=preview.basis.text,
            attestations=frozenset(),
        )
    with pytest.raises(ModerationRefusedError):
        await service.reject(review.moderator, part, facts=REFUSED_FACTS, ground=REFUSED_GROUND)

    assert (await site.contribution(part)).status == "awaiting_review"
    assert not await site.rows("SELECT id FROM moderation_action")


# S25-a33 (the lock rule, ADR-0033): a decision holds the contribution's account first, then the
# contribution. A withdrawal or a deletion of that account waits for an approval, which wins;
# an approval waits for a withdrawal, then finds the contribution withdrawn. None deadlocks.
async def test_a_decision_and_the_contributors_changes_wait_for_each_other(
    review: Review,
) -> None:
    site = review.site
    first = await review.held(PART)
    second = await review.held(OUTSIDE)
    contributions = Contributions(site.uow, max_quote_chars=3000)

    # A withdrawal holds the account: the approval waits, then finds it withdrawn.
    withdrawing_uow, reached, go = paused(site.session_factory)
    withdrawing = asyncio.create_task(
        Contributions(withdrawing_uow, max_quote_chars=3000).withdraw(site.account, second)
    )
    await reached.wait()
    late = asyncio.create_task(
        review.service().approve(
            review.moderator,
            second,
            facts=FACTS,
            ground=GROUND,
            expected_text=OUTSIDE,
            attestations=frozenset({Attestation.PERSONS_WORDS}),
        )
    )
    await waiting_for_the_account(site.session_factory, 1)
    go.set()
    withdrawn, refused = await asyncio.wait_for(
        asyncio.gather(withdrawing, late, return_exceptions=True), timeout=30
    )
    assert not isinstance(withdrawn, BaseException), withdrawn
    assert isinstance(refused, InvalidTransition), refused
    assert (await site.contribution(second)).status == "withdrawn"

    # An approval holds the account: a withdrawal and a deletion wait; the approval wins.
    approving_uow, reached, go = paused(site.session_factory)
    approving = asyncio.create_task(
        review.service(uow_factory=approving_uow).approve(
            review.moderator,
            first,
            facts=FACTS,
            ground=GROUND,
            expected_text=PAGE_PART,
            attestations=frozenset(),
        )
    )
    await reached.wait()
    waiting = [asyncio.create_task(contributions.withdraw(site.account, first))]
    await waiting_for_the_account(site.session_factory, 1)
    deletion = DeleteAccount(site.uow, secret="secret-des-tests", clock=site.clock)
    waiting.append(asyncio.create_task(deletion.run(site.account.id, by=site.account.id)))
    await waiting_for_the_account(site.session_factory, 1, lock="FOR UPDATE")
    go.set()
    approved, too_late, deleted = await asyncio.wait_for(
        asyncio.gather(approving, *waiting, return_exceptions=True), timeout=30
    )
    assert not isinstance(approved, BaseException), approved
    assert isinstance(too_late, InvalidTransition), too_late
    assert not isinstance(deleted, BaseException), deleted
    assert (await site.contribution(first)).status == "published"
    assert await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=first)


# S25-a34: the contributions an account held when it was deleted, before a deletion withdrew
# them too, are refused, never approved: nothing is published in the name of a deleted account,
# and the refusal is written for no one.
async def test_the_held_contribution_of_a_deleted_account_can_only_be_refused(
    review: Review, owner_engine: Engine
) -> None:
    site = review.site
    part = await review.held(PART)
    with owner_engine.begin() as connection:  # deleted as S19 to S24 deleted it
        connection.execute(
            text("UPDATE app_user SET deleted_at = :at WHERE id = :id"),
            {"at": site.clock(), "id": site.account.id},
        )
    service = review.service()

    with pytest.raises(AccountGoneError):
        await service.approve(
            review.moderator,
            part,
            facts=FACTS,
            ground=GROUND,
            expected_text=PAGE_PART,
            attestations=frozenset(),
        )
    refused = await service.reject(
        review.moderator, part, facts=REFUSED_FACTS, ground=REFUSED_GROUND
    )

    assert refused.action.sent_to_author is False
    assert (await site.contribution(part)).status == "rejected"
    decision = await site.one("SELECT sent_to_author FROM moderation_action")
    assert decision.sent_to_author is False
    assert not await site.rows("SELECT id FROM statement WHERE contribution_id = :id", id=part)
