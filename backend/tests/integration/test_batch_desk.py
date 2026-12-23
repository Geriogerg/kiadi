# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moderator decides a batch of entries once its sample is checked (roadmap S37, ADR-0037).

The batch is uploaded by an importer and sampled by the worker itself, on fictional pages
(``test_sample_batches``): the moderator reads its sheet (the sampled lines, what the checks
found, the importer's earlier batches) and its entries, then accepts it (its lines published
behind one gate, in the importer's name, at the level ``sample_checked``), refuses it, or,
once published, withdraws it; an appeal of a refusal or of a withdrawal is answered once. As
the application role; synthetic words of fictional persons.
"""

import asyncio
import time
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.embed_passages import EmbedPassages
from paroles.application.entry_writer import EntryWriter
from paroles.application.export_statements import ExportStatements
from paroles.application.import_batches import ImportBatches
from paroles.application.import_statements import ImportStatements
from paroles.application.notify_decisions import DecisionNotifier
from paroles.application.review_batches import ACCEPTED, WITHDRAWN_WITH_BATCH, ReviewBatches
from paroles.application.sample_batches import SampleBatches
from paroles.application.search_passages import SearchPassages
from paroles.domain.accounts import IMPORTER_ROLE
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entities import AppUser, Contribution, VerificationCheck
from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS, EntryV1, Licence
from paroles.domain.enums import (
    CheckKind,
    CheckResult,
    ContributionKind,
    ContributionStatus,
    ModerationActionKind,
    PersonStatus,
    ReportStatus,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import (
    AppealRefusedError,
    BatchWithdrawnError,
    ConflictError,
    InvalidTransition,
    ModerationRefusedError,
    NotFoundError,
    ReasonsNameANotifierError,
)
from paroles.domain.ids import (
    ContributionId,
    ModerationActionId,
    ReportId,
    StatementId,
    UserId,
    VerificationCheckId,
    uuid7,
)
from paroles.domain.import_batch import SampleVerdict
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.search import SearchFilters
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchFailure, FetchOutcome
from paroles.ports.repositories import ChangeContext

from .conftest import PII_KEY
from .test_appeals import ADDRESS, SITE_URL, WHY, with_address
from .test_review_contributions import Review, review
from .test_statement_decisions import NOTIFIER, reported
from .test_verify_contributions import (
    ENGINE_VERSION,
    KNOWN,
    MEDIA,
    NOW,
    QID,
    SECOND_SAID,
    DecidingSlowly,
    FakeFetcher,
    Site,
    article,
    decision_locks_waited_for,
    received,
)

__all__ = ["review"]  # the fixture, used by name

pytestmark = pytest.mark.integration

FACTS = "Des faits inventés pour le test du lot."
GROUND = "Un motif inventé pour le test du lot."
CIPHER = FernetCipher(PII_KEY)


def said(n: int) -> str:
    return f"Nous ouvrirons {n} classes de plus dans le canton l'an prochain."


def page(n: int) -> str:
    return f"{KNOWN}-{n}"


def an_entry(n: int, words: str | None = None, *, qid: str = QID, **source: str) -> EntryV1:
    return EntryV1.model_validate(
        {
            "format": "paroles.statement/1",
            "person": {"wikidata_qid": qid},
            "text": words or said(n),
            "language": "fr",
            "source": {"url": page(n), "kind": "press_article", "license": "cc-by-4.0"} | source,
            "attribution": {"method": "manual"},
            "provenance": {
                "adapter": "tableur-fictif",
                "adapter_version": "1",
                "retrieved_at": "2026-12-16T10:00:00+00:00",
            },
        }
    )


class Told:
    """Stands for who tells a decision: remembers what it was asked to tell, and that the
    decision was committed by then."""

    def __init__(self, site: Site) -> None:
        self.site = site
        self.decisions: list[ModerationActionId] = []
        self.notifiers: list[ReportId] = []

    async def notify(self, action_id: ModerationActionId) -> None:
        assert await self.site.rows("SELECT id FROM moderation_action WHERE id = :id", id=action_id)
        self.decisions.append(action_id)

    async def tell_notifier(self, report_id: ReportId) -> None:
        self.notifiers.append(report_id)


class Desk:
    """The review's site, its account (or another) made an importer, and the desk of the
    batches."""

    def __init__(self, review: Review) -> None:
        self.review = review
        self.site: Site = review.site
        self.moderator = review.moderator
        self.importer_id: UserId = review.site.account.id

    async def open(self, importer: UserId | None = None) -> "Desk":
        self.importer_id = importer or self.importer_id
        async with self.site.uow() as uow:
            await uow.users.set_roles(self.importer_id, (IMPORTER_ROLE,))
            await uow.commit()
        return self

    async def importer(self) -> AppUser:
        async with self.site.uow() as uow:
            found = await uow.users.get(self.importer_id)
        assert found is not None
        return found

    def service(self, **options: Any) -> ReviewBatches:
        return ReviewBatches(
            options.pop("uow_factory", self.site.uow),
            writer=EntryWriter(publishers={MEDIA.domain: MEDIA}),
            engine_version=ENGINE_VERSION,
            clock=self.site.clock,
            **options,
        )

    async def uploaded(self, entries: Mapping[int, EntryV1]) -> ContributionId:
        batch = await ImportBatches(
            self.site.uow,
            publishers=RegisteredPublishers((MEDIA,)),
            max_quote_chars=3_000,
            max_entries=5_000,
            clock=self.site.clock,
        ).upload(await self.importer(), licence=Licence.CC_BY_4_0, lines=list(entries.items()))
        return batch.contribution.id

    async def sampled(
        self,
        count: int = 5,
        *,
        entries: Mapping[int, EntryV1] | None = None,
        pages: Mapping[int, Any] | None = None,
        sample_size: int = 3,
    ) -> ContributionId:
        """A batch of ``count`` lines (or ``entries``), its sample checked by the worker on
        pages that hold each line's words (or ``pages``): it waits for a moderator."""
        entries = entries or {n: an_entry(n) for n in range(1, count + 1)}
        batch_id = await self.uploaded(entries)
        answers: dict[str, Any] = {page(n): received(page(n), article(said(n))) for n in entries}
        answers |= {page(n): answer for n, answer in (pages or {}).items()}
        await SampleBatches(
            self.site.uow,
            fetcher=FakeFetcher(answers),
            reader=InProcessReader(),
            publishers=RegisteredPublishers((MEDIA,)),
            policy=RetryPolicy(),
            sample_size=sample_size,
            work_timeout_s=30.0,
            engine_version=ENGINE_VERSION,
            clock=self.site.clock,
        ).run_once()
        assert (await self.site.contribution(batch_id)).status == "awaiting_review"
        self.site.clock.advance(minutes=1)
        return batch_id

    async def accepted(self, count: int = 3) -> ContributionId:
        batch_id = await self.sampled(count)
        await self.service().accept(self.moderator, batch_id, facts=FACTS, ground=GROUND)
        self.site.clock.advance(minutes=1)
        return batch_id

    async def statements(self, batch_id: ContributionId) -> list[Any]:
        return await self.site.rows(
            "SELECT s.id, s.text, s.visibility, s.verification_level, s.layer, s.contributor_id,"
            " c.batch_id, c.kind, c.status, src.license"
            " FROM statement s JOIN contribution c ON c.id = s.contribution_id"
            " JOIN source src ON src.id = s.source_id"
            " WHERE c.batch_id = :id ORDER BY s.text",
            id=batch_id,
        )

    async def actions(self, batch_id: ContributionId) -> list[Any]:
        return await self.site.rows(
            "SELECT id, action, target_type, sent_to_author, facts_and_circumstances,"
            " legal_or_policy_ground, notified_at FROM moderation_action"
            " WHERE target_id = :id ORDER BY created_at, id",
            id=batch_id,
        )

    async def appeal(self, batch_id: ContributionId, decision_id: ModerationActionId) -> None:
        self.site.clock.advance(hours=1)
        await Contributions(self.site.uow, max_quote_chars=3000, clock=self.site.clock).appeal(
            await self.importer(), batch_id, decision_id=decision_id, explanation=WHY
        )

    async def imported(self, entry: EntryV1, visibility: Visibility) -> None:
        """Words written by the maintainer's import, then given ``visibility`` (a public one
        checked by a person, as a press article the maintainer imports waits for one)."""
        await ImportStatements(
            self.site.uow,
            publishers={MEDIA.domain: MEDIA},
            now=lambda: NOW,
            engine_version="test",
        ).run([(1, entry)], contributor_handle="bot:an")
        [row] = await self.site.rows("SELECT id FROM statement WHERE text = :t", t=entry.text)
        async with self.site.uow() as uow:
            found = await uow.statements.get(StatementId(row.id))
            assert found is not None
            level = (
                VerificationLevel.HUMAN_VERIFIED
                if visibility is Visibility.PUBLIC
                else found.verification_level
            )
            await uow.statements.update(
                replace(found, visibility=visibility, verification_level=level),
                ChangeContext(author_id=self.moderator.id, reason="test"),
            )
            await uow.commit()


@pytest.fixture
async def desk(review: Review) -> Desk:
    return await Desk(review).open()


async def visibilities(desk: Desk, batch_id: ContributionId) -> dict[StatementId, str]:
    return {row.id: row.visibility for row in await desk.statements(batch_id)}


# --- a47 ---------------------------------------------------------------------------------------


async def test_the_sheet_puts_the_contradicted_lines_first_with_the_importers_earlier_batches(
    desk: Desk,
) -> None:
    site = desk.site
    earlier = await desk.uploaded({1: an_entry(9)})
    async with site.uow() as uow:
        found = await uow.contributions.get(earlier)
        assert found is not None
        await uow.contributions.set_status(found.apply(ContributionEvent.WITHDRAW))
        await uow.commit()
    site.clock.advance(minutes=1)
    gone = FetchFailure(FetchOutcome.NOT_FOUND, "http_404")
    other_words = "Le conseil n'a pas encore décidé du nombre de classes."
    batch_id = await desk.sampled(
        pages={2: received(page(2), article(other_words)), 4: gone}, sample_size=5
    )

    sheet = await desk.service().sheet(desk.moderator, batch_id)

    assert [(line.line, line.verdict) for line in sheet.sample] == [
        (2, SampleVerdict.CONTRADICTED),
        (4, SampleVerdict.UNREAD),
        (1, SampleVerdict.FOUND),
        (3, SampleVerdict.FOUND),
        (5, SampleVerdict.FOUND),
    ]
    assert sheet.contradicted
    assert sheet.sample[0].entry.text == said(2)
    assert {check.code for check in sheet.sample[0].checks} >= {"valid", "reachable"}
    assert (sheet.licence, sheet.entries, sheet.skipped) == (Licence.CC_BY_4_0, 5, 0)
    assert (sheet.importer_handle, sheet.account_deleted) == (site.account.handle, False)
    assert [(each.id, each.status) for each in sheet.earlier] == [
        (earlier, ContributionStatus.WITHDRAWN)
    ]
    assert (sheet.decisions, sheet.appeal) == ((), None)
    with pytest.raises(ModerationRefusedError):
        await desk.service().sheet(site.account, batch_id)
    with pytest.raises(NotFoundError):
        await desk.service().sheet(desk.moderator, ContributionId(uuid7()))


# --- a48 ---------------------------------------------------------------------------------------


async def test_the_entries_of_a_batch_are_read_page_by_page(desk: Desk) -> None:
    batch_id = await desk.sampled(5)
    service = desk.service()

    first = await service.entries(desk.moderator, batch_id, limit=2)
    second = await service.entries(desk.moderator, batch_id, after=first.next_after, limit=2)
    last = await service.entries(desk.moderator, batch_id, after=second.next_after, limit=2)

    assert [(each.line, each.entry.text) for each in first.lines] == [(1, said(1)), (2, said(2))]
    assert [each.line for each in second.lines] == [3, 4]
    assert ([each.line for each in last.lines], last.next_after) == ([5], None)


# --- a49, a50 ------------------------------------------------------------------------------------


async def test_an_accepted_batch_publishes_its_lines_in_the_importers_name_and_licence(
    desk: Desk,
) -> None:
    site = desk.site
    batch_id = await desk.sampled(4)

    decided = await desk.service().accept(
        desk.moderator, batch_id, facts=f" {FACTS} ", ground=GROUND
    )

    assert (decided.statements, decided.left_out) == (4, 0)
    assert decided.batch.status is ContributionStatus.PUBLISHED
    rows = await desk.statements(batch_id)
    assert [row.text for row in rows] == sorted(said(n) for n in range(1, 5))
    assert {tuple(row)[2:] for row in rows} == {
        (
            "public",
            "sample_checked",
            "community",
            site.account.id,
            batch_id,
            "add_statement",
            "published",
            "cc-by-4.0",
        )
    }
    reasons = await site.rows(
        "SELECT DISTINCT reason FROM revision WHERE entity_type = 'statement'"
    )
    assert [row.reason for row in reasons] == [ACCEPTED]
    [action] = await desk.actions(batch_id)
    assert tuple(action)[1:6] == ("approve", "contribution", True, FACTS, GROUND)
    assert (await site.contribution(batch_id)).status == "published"


async def test_an_accepted_batch_is_found_by_the_search(desk: Desk, hashing_embedder: Any) -> None:
    site = desk.site
    await desk.accepted(3)
    embedder = hashing_embedder()

    await EmbedPassages(site.uow, embedder).run()
    hits = await SearchPassages(site.uow, embedder).run(
        site.person.id, "ouvrir 2 classes de plus dans le canton", SearchFilters(), limit=5
    )

    assert said(2) in [hit.passage.text for hit in hits]


# --- a51 ---------------------------------------------------------------------------------------


async def test_lines_the_sample_rules_out_are_never_published(desk: Desk) -> None:
    held = "Nous ouvrirons 2 classes de plus"  # a part of the sentence on its page
    entries = {n: an_entry(n) for n in range(1, 5)} | {2: an_entry(2, held)}
    contradicted = received(page(1), article("Le conseil n'a pas encore décidé du nombre."))
    gone = FetchFailure(FetchOutcome.NOT_FOUND, "http_404")
    batch_id = await desk.sampled(entries=entries, pages={1: contradicted, 3: gone}, sample_size=4)
    sheet = await desk.service().sheet(desk.moderator, batch_id)
    assert {line.line: line.verdict for line in sheet.sample} == {
        1: SampleVerdict.CONTRADICTED,
        2: SampleVerdict.HELD,
        3: SampleVerdict.UNREAD,
        4: SampleVerdict.FOUND,
    }

    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert (decided.statements, decided.left_out) == (1, 3)
    assert [row.text for row in await desk.statements(batch_id)] == [said(4)]


async def test_lines_the_base_rules_out_at_the_decision_are_never_published(desk: Desk) -> None:
    site = desk.site
    inactive = await site.add_person("Dominique Fictive", "Q999999902")
    another = await site.add_person("Alix Fictive", "Q999999903")
    # Words the maintainer imported, not public yet when the batch is uploaded.
    await desk.imported(an_entry(1), Visibility.HIDDEN_PENDING)
    # Words of their own: a statement the moderation hides overlaps the person's similar words.
    hidden = an_entry(2, "Les familles auront une réponse avant les vacances de printemps.")
    await desk.imported(hidden, Visibility.HIDDEN_PENDING)
    await desk.imported(an_entry(3, qid=another.wikidata_qid), Visibility.HIDDEN_PENDING)
    other_licence = an_entry(4, "D'autres mots sur la même page.", license="cc-by-sa-4.0")
    await desk.imported(other_licence, Visibility.HIDDEN_PENDING)
    entries = {n: an_entry(n) for n in range(1, 8)} | {
        2: hidden,
        6: an_entry(6, qid=inactive.wikidata_qid),
    }
    batch_id = await desk.sampled(entries=entries, sample_size=1)
    # Meanwhile, on the site: the words of line 1 become public; those of line 2 are hidden by
    # the moderation; another person's words on line 3's page become public; line 4's page,
    # public under another licence; line 6's person, no longer active.
    await desk.imported(an_entry(1), Visibility.PUBLIC)
    await desk.imported(hidden, Visibility.HIDDEN_MODERATED)
    await desk.imported(an_entry(3, qid=another.wikidata_qid), Visibility.PUBLIC)
    await desk.imported(other_licence, Visibility.PUBLIC)
    async with site.uow() as uow:
        await uow.persons.update(
            replace(inactive, status=PersonStatus.REJECTED),
            ChangeContext(author_id=desk.moderator.id, reason="test"),
        )
        await uow.commit()

    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert sorted(row.text for row in await desk.statements(batch_id)) == [said(5), said(7)]
    assert (decided.statements, decided.left_out) == (2, 5)


# Review of S37a: a line goes public on the source it names, at its address and under the
# batch's licence. A source the base already holds, even one only hidden words show, keeps its
# address and its licence: a line it would take to another address or licence is left out.
async def test_a_line_the_base_holds_at_another_address_or_licence_is_never_published(
    desk: Desk,
) -> None:
    await desk.imported(
        an_entry(9, "Des mots que personne ne voit plus.", external_id="article-7"),
        Visibility.HIDDEN_MODERATED,
    )
    await desk.imported(
        an_entry(2, "D'autres mots que personne ne voit.", license="cc-by-sa-4.0"),
        Visibility.HIDDEN_MODERATED,
    )
    entries = {1: an_entry(1, external_id="article-7"), 2: an_entry(2), 3: an_entry(3)}
    batch_id = await desk.sampled(entries=entries)

    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert [row.text for row in await desk.statements(batch_id)] == [said(3)]
    assert (decided.statements, decided.left_out) == (1, 2)


# Review of the S37a fixes: a batch holds texts only. A source the base already holds as a video
# (even one only hidden words show) keeps its kind: a text line at its address is left out, never
# published inside a recording without its moment.
async def test_a_line_whose_page_the_base_holds_as_a_recording_is_never_published(
    desk: Desk,
) -> None:
    video = EntryV1.model_validate(
        an_entry(2, "Des mots dits devant la caméra, inventés.", kind="video").to_json_dict()
        | {"locator": {"start_ms": 1_000, "end_ms": 5_000}}
    )
    await desk.imported(video, Visibility.HIDDEN_MODERATED)
    batch_id = await desk.sampled(entries={2: an_entry(2), 3: an_entry(3)})

    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert [row.text for row in await desk.statements(batch_id)] == [said(3)]
    assert (decided.statements, decided.left_out) == (1, 1)


# Review of S37a (principle 4): words a check found contradicted by their page are never public.
# A batch publishes none of them, even when its own sample does not draw them: the contradicted
# line of an earlier batch, or the words of a proposal refused for them.
async def test_words_a_check_already_contradicted_are_never_published_by_a_batch(
    desk: Desk,
) -> None:
    contradicted = received(page(1), article("Le conseil n'a pas encore décidé du nombre."))
    earlier = await desk.sampled(
        entries={n: an_entry(n) for n in range(1, 4)}, pages={1: contradicted}, sample_size=3
    )
    await desk.service().refuse(desk.moderator, earlier, facts=FACTS, ground=GROUND)
    async with desk.site.uow() as uow:
        refused = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=desk.importer_id,
            kind=ContributionKind.ADD_STATEMENT,
            payload=an_entry(4).to_json_dict(),
            created_at=desk.site.clock.now,
            status=ContributionStatus.AUTO_REJECTED,
            decided_at=desk.site.clock.now,
        )
        await uow.contributions.add(refused)
        await uow.checks.add(
            VerificationCheck(
                id=VerificationCheckId(uuid7()),
                contribution_id=refused.id,
                kind=CheckKind.TEXT_MATCH,
                result=CheckResult.FAIL,
                engine="verbatim",
                engine_version=ENGINE_VERSION,
                created_at=desk.site.clock.now,
            )
        )
        await uow.commit()
    # Every page holds its words now, and the sample draws every line: all found.
    batch_id = await desk.sampled(entries={n: an_entry(n) for n in range(1, 6)}, sample_size=5)

    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert sorted(row.text for row in await desk.statements(batch_id)) == [
        said(2),
        said(3),
        said(5),
    ]
    assert (decided.statements, decided.left_out) == (3, 2)


# Review of S37a: a batch's lines were validated at its upload, under the server's longest text
# then (``PAROLES_IMPORT_MAX_TEXT_CHARS``, raised for long speeches); read again by the worker,
# the desk and the line's own page, they pass whatever the default.
async def test_a_line_longer_than_the_default_text_is_read_again_everywhere(desk: Desk) -> None:
    long = " ".join([said(1)] * (DEFAULT_MAX_TEXT_CHARS // len(said(1)) + 1))
    line = EntryV1.model_validate(
        an_entry(1).to_json_dict() | {"text": long}, context={"max_text_chars": len(long)}
    )
    batch_id = await desk.sampled(
        entries={1: line}, pages={1: received(page(1), article(long))}, sample_size=1
    )

    sheet = await desk.service().sheet(desk.moderator, batch_id)
    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    [child] = await desk.site.rows("SELECT id FROM contribution WHERE batch_id = :id", id=batch_id)
    view = await Contributions(desk.site.uow, max_quote_chars=3000, clock=desk.site.clock).get(
        await desk.importer(), ContributionId(child.id)
    )

    exported: list[dict[str, Any]] = []
    await ExportStatements(desk.site.uow).run(exported.append)

    assert [each.verdict for each in sheet.sample] == [SampleVerdict.FOUND]
    assert decided.statements == 1
    assert view.entry is not None
    assert view.entry.text == long
    assert [each["text"] for each in exported] == [long]  # the export too (review of the fixes)


# --- a52 ---------------------------------------------------------------------------------------


@pytest.mark.slow
async def test_a_batch_of_the_largest_size_on_distinct_sources_is_accepted(desk: Desk) -> None:
    count = 5_000
    batch_id = await desk.sampled(count, sample_size=20)

    started = time.monotonic()
    decided = await desk.service().accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    took = time.monotonic() - started

    assert (decided.statements, decided.left_out) == (count, 0)
    assert took < 120, f"an acceptance of {count} lines took {took:.0f} s"


# --- a53 ---------------------------------------------------------------------------------------


async def test_an_acceptance_waits_for_a_decision_in_progress_and_holds_the_next(
    desk: Desk,
) -> None:
    site = desk.site
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article(also=SECOND_SAID))})
    first_batch = await desk.sampled(entries={1: an_entry(1), 2: an_entry(2)})
    second_batch = await desk.sampled(entries={3: an_entry(3), 4: an_entry(4)})

    # A decision of the worker holds its locks: the acceptance waits for it. (Another
    # person's contribution: the importer's own would hold their account first.)
    contributor = await site.add_account("dominique-t")
    await site.submit(account=contributor)
    reached, go = asyncio.Event(), asyncio.Event()
    slow = site.worker(
        fetcher,
        uow_factory=lambda: DecidingSlowly(site.session_factory, reached=reached, go=go),
    )
    deciding = asyncio.create_task(slow.check_next())
    await asyncio.wait_for(reached.wait(), timeout=10)
    accepting = asyncio.create_task(
        desk.service().accept(desk.moderator, first_batch, facts=FACTS, ground=GROUND)
    )
    waited = await decision_locks_waited_for(site)
    go.set()
    await asyncio.wait_for(asyncio.gather(deciding, accepting), timeout=30)
    assert waited, "the acceptance never waited for the decision in progress"

    # An acceptance holds the gate: the next decision of the worker waits for it.
    await site.submit(said=SECOND_SAID, account=contributor)
    reached, go = asyncio.Event(), asyncio.Event()
    slow_desk = desk.service(
        uow_factory=lambda: DecidingSlowly(site.session_factory, reached=reached, go=go)
    )
    accepting = asyncio.create_task(
        slow_desk.accept(desk.moderator, second_batch, facts=FACTS, ground=GROUND)
    )
    await asyncio.wait_for(reached.wait(), timeout=10)
    deciding = asyncio.create_task(site.worker(fetcher).check_next())
    waited = await decision_locks_waited_for(site)
    go.set()
    await asyncio.wait_for(asyncio.gather(deciding, accepting), timeout=30)
    assert waited, "the worker's decision never waited for the acceptance"
    assert len(await desk.statements(first_batch)) == len(await desk.statements(second_batch)) == 2
    assert len(await site.statements()) == 6


# --- a54 ---------------------------------------------------------------------------------------


async def test_a_refused_batch_publishes_nothing_and_its_appeal_reopens_it_once(
    desk: Desk,
) -> None:
    site = desk.site
    batch_id = await desk.sampled(3)

    refused = await desk.service().refuse(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert refused.batch.status is ContributionStatus.REJECTED
    assert await desk.statements(batch_id) == []
    await desk.appeal(batch_id, refused.action.id)
    assert (await site.contribution(batch_id)).status == "awaiting_review"
    sheet = await desk.service().sheet(desk.moderator, batch_id)
    assert sheet.appeal is not None
    assert [decision.id for decision in sheet.decisions] == [refused.action.id]
    upheld = await desk.service().refuse(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    [appeal] = await site.rows("SELECT status, outcome_id FROM appeal")
    assert tuple(appeal) == ("upheld", upheld.action.id)
    with pytest.raises(AppealRefusedError):
        await desk.appeal(batch_id, upheld.action.id)
    assert await desk.statements(batch_id) == []


# --- a55, a56 ------------------------------------------------------------------------------------


async def test_a_withdrawn_batch_disappears_with_its_statements_and_their_reports_are_closed(
    desk: Desk,
) -> None:
    site = desk.site
    batch_id = await desk.accepted(3)
    [first, *_] = await desk.statements(batch_id)
    report = await reported(desk.review, first.id, name="Alix Témoin", address="alix@example.org")
    told = Told(site)

    withdrawn = await desk.service(notifier=told, cipher=CIPHER).withdraw(
        desk.moderator, batch_id, facts=FACTS, ground=GROUND
    )

    assert withdrawn.batch.status is ContributionStatus.HIDDEN_MODERATED
    assert withdrawn.statements == 3
    assert set((await visibilities(desk, batch_id)).values()) == {"hidden_moderated"}
    latest = await site.rows(
        "SELECT DISTINCT ON (entity_id) reason FROM revision WHERE entity_type = 'statement'"
        " ORDER BY entity_id, revision DESC"
    )
    assert {row.reason for row in latest} == {WITHDRAWN_WITH_BATCH}
    [state] = await site.rows("SELECT status, decision_id FROM report WHERE id = :id", id=report.id)
    assert tuple(state) == ("actioned", withdrawn.action.id)
    assert (told.decisions, told.notifiers) == ([withdrawn.action.id], [report.id])
    assert [row.action for row in await desk.actions(batch_id)] == ["approve", "hide"]
    assert {row.status for row in await desk.statements(batch_id)} == {"published"}


async def test_restoring_a_withdrawn_batch_restores_only_what_its_withdrawal_hid(
    desk: Desk,
) -> None:
    batch_id = await desk.accepted(3)
    first, *others = await desk.statements(batch_id)
    await desk.review.hidden(first.id)  # hidden on its own, before
    withdrawn = await desk.service().withdraw(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    assert withdrawn.statements == 2
    await desk.appeal(batch_id, withdrawn.action.id)
    assert (await desk.site.contribution(batch_id)).status == "hidden_moderated"

    restored = await desk.service().restore(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert restored.batch.status is ContributionStatus.PUBLISHED
    assert restored.statements == 2
    shown = await visibilities(desk, batch_id)
    assert shown[first.id] == "hidden_moderated"
    assert {shown[other.id] for other in others} == {"public"}
    [appeal] = await desk.site.rows("SELECT status, outcome_id FROM appeal")
    assert tuple(appeal) == ("reversed", restored.action.id)
    with pytest.raises(AppealRefusedError):
        await desk.appeal(batch_id, restored.action.id)


# Review of S37a: a withdrawn batch keeps all its lines out of sight. A line hidden on its own
# before the withdrawal is not restored alone (the answer to its appeal, or the command line)
# while its batch stays withdrawn; once the batch is restored, it may be.
async def test_a_line_of_a_withdrawn_batch_is_not_restored_alone(desk: Desk) -> None:
    batch_id = await desk.accepted(3)
    first, *_ = await desk.statements(batch_id)
    await desk.review.hidden(first.id)
    await desk.service().withdraw(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    with pytest.raises(BatchWithdrawnError):
        await desk.review.hidden(first.id, ModerationActionKind.RESTORE)

    assert (await visibilities(desk, batch_id))[first.id] == "hidden_moderated"
    await desk.service().restore(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    await desk.review.hidden(first.id, ModerationActionKind.RESTORE)
    assert (await visibilities(desk, batch_id))[first.id] == "public"


# Review of the S37a fixes (ADR-0036 point 20): no decision on a batch names who reported one of
# its statements, whatever became of the report: its facts go to the importer, its ground to the
# notifiers a restore tells again.
async def test_no_decision_on_a_batch_names_who_reported_one_of_its_statements(
    desk: Desk,
) -> None:
    batch_id = await desk.accepted(2)
    first, *_ = await desk.statements(batch_id)
    await reported(desk.review, first.id, name=NOTIFIER, status=ReportStatus.REJECTED)
    named = f"Signalé par {NOTIFIER}, à tort."

    with pytest.raises(ReasonsNameANotifierError):
        await desk.service().withdraw(desk.moderator, batch_id, facts=named, ground=GROUND)
    withdrawn = await desk.service().withdraw(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    await desk.appeal(batch_id, withdrawn.action.id)
    with pytest.raises(ReasonsNameANotifierError):
        await desk.service().restore(desk.moderator, batch_id, facts=named, ground=GROUND)
    with pytest.raises(ReasonsNameANotifierError):
        await desk.service().uphold(desk.moderator, batch_id, facts=FACTS, ground=named)

    assert (await desk.site.contribution(batch_id)).status == "hidden_moderated"
    assert [row.visibility for row in await desk.statements(batch_id)] == ["hidden_moderated"] * 2


# --- a57 ---------------------------------------------------------------------------------------


async def test_each_batch_decision_writes_one_action_and_tells_the_importer_after_the_commit(
    desk: Desk,
) -> None:
    site = desk.site
    await with_address(desk.review)
    mailer = RecordingMailer()
    notifier = DecisionNotifier(site.uow, CIPHER, mailer, site_url=SITE_URL, clock=site.clock)
    service = desk.service(notifier=notifier)
    refused_batch = await desk.sampled(entries={1: an_entry(1)})
    batch_id = await desk.sampled(entries={2: an_entry(2), 3: an_entry(3)})

    refused = await service.refuse(desk.moderator, refused_batch, facts=FACTS, ground=GROUND)
    accepted = await service.accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    withdrawn = await service.withdraw(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    await desk.appeal(batch_id, withdrawn.action.id)
    upheld = await service.uphold(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    assert [row.action for row in await desk.actions(refused_batch)] == ["reject"]
    assert [row.action for row in await desk.actions(batch_id)] == ["approve", "hide", "uphold"]
    every = [*await desk.actions(refused_batch), *await desk.actions(batch_id)]
    assert all(row.notified_at is not None for row in every)
    assert [mail.to for mail in mailer.sent] == [ADDRESS] * 4
    for mail, decided in zip(mailer.sent, (refused, accepted, withdrawn, upheld), strict=True):
        assert str(decided.action.id) in mail.subject
        assert "votre lot" in mail.body
        assert FACTS in mail.body
    assert "« Vérifiée sur un échantillon »" in mailer.sent[1].body
    events = await site.rows(
        "SELECT action FROM audit_event WHERE action LIKE 'moderation.%'"
        " AND action != 'moderation.notified' ORDER BY created_at, id"
    )
    assert [row.action for row in events] == [
        "moderation.reject",
        "moderation.approve",
        "moderation.hide",
        "moderation.uphold",
    ]


# --- a58, a59 ------------------------------------------------------------------------------------


async def test_a_batch_is_not_decided_twice_nor_while_its_sample_runs(desk: Desk) -> None:
    batch_id = await desk.sampled(2)
    service = desk.service()
    with pytest.raises(InvalidTransition):
        await service.withdraw(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    await service.accept(desk.moderator, batch_id, facts=FACTS, ground=GROUND)

    for decide in (service.accept, service.refuse, service.restore):
        with pytest.raises(InvalidTransition):
            await decide(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    with pytest.raises(ConflictError):  # no appeal to answer
        await service.uphold(desk.moderator, batch_id, facts=FACTS, ground=GROUND)
    waiting = await desk.uploaded({3: an_entry(3)})
    for decide in (service.accept, service.refuse):
        with pytest.raises(InvalidTransition):
            await decide(desk.moderator, waiting, facts=FACTS, ground=GROUND)
    assert len(await desk.actions(batch_id)) == 1
    assert len(await desk.statements(batch_id)) == 2


async def test_a_deleted_importers_batch_is_withdrawn_and_no_longer_decided(desk: Desk) -> None:
    site = desk.site
    waiting = await desk.sampled(2)
    published = await desk.accepted(3)

    await DeleteAccount(site.uow, secret="secret-des-tests", clock=site.clock).run(
        site.account.id, by=site.account.id
    )

    assert (await site.contribution(waiting)).status == "withdrawn"
    with pytest.raises(InvalidTransition):
        await desk.service().accept(desk.moderator, waiting, facts=FACTS, ground=GROUND)
    # What was published stays the moderation's to withdraw; nobody is told.
    withdrawn = await desk.service().withdraw(desk.moderator, published, facts=FACTS, ground=GROUND)
    assert withdrawn.action.sent_to_author is False


# --- a61 ---------------------------------------------------------------------------------------


async def test_a_child_of_a_batch_is_never_reviewed_alone(desk: Desk) -> None:
    batch_id = await desk.accepted(2)
    [child, _] = await desk.site.rows(
        "SELECT id FROM contribution WHERE batch_id = :id ORDER BY id", id=batch_id
    )
    service = desk.review.service()

    with pytest.raises(NotFoundError):
        await service.item(desk.moderator, child.id)
    with pytest.raises(NotFoundError):
        await service.preview(desk.moderator, child.id)
    with pytest.raises(NotFoundError):
        await service.reject(desk.moderator, child.id, facts=FACTS, ground=GROUND)
