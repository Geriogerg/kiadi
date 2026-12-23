# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file of entries uploaded on the site becomes one batch (roadmap S37, ADR-0037): every line
passes the format, the rules of a contribution and the persons of the site, or the whole file
is refused; nothing is published before a moderator accepts the batch. The answer never tells
what is not public. Fictional persons and invented words only."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application import import_batches
from paroles.application.import_batches import ImportBatches
from paroles.application.import_statements import ImportStatements
from paroles.application.seed import seed_bot_users
from paroles.domain.accounts import IMPORTER_ROLE, TERMS_VERSION
from paroles.domain.entities import AppUser, Person
from paroles.domain.entry_format import EntryErrorCode, EntryV1, Licence
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    PersonKind,
    PersonStatus,
    PublisherKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.errors import BatchRefusedError, NotAnImporterError
from paroles.domain.ids import PersonId, UserId, uuid7
from paroles.domain.import_batch import BatchPayload
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.registry import RegistryPublisher
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

C = EntryErrorCode
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
QID = "Q100000001"
PAGE = "https://www.journal-fictif.fr/politique/entretien-fictif"
SAID = "Nous ouvrirons les bibliothèques le dimanche dans chaque quartier."


def an_entry(**changes: Any) -> EntryV1:
    """A valid entry of a fictional person; ``source`` is merged."""
    source = {"url": PAGE, "kind": "press_article", "license": "cc-by-4.0"}
    source.update(changes.pop("source", {}))
    data: dict[str, Any] = {
        "format": "paroles.statement/1",
        "person": {"wikidata_qid": QID},
        "text": SAID,
        "language": "fr",
        "source": source,
        "attribution": {"method": "manual"},
        "provenance": {
            "adapter": "tableur-fictif",
            "adapter_version": "1",
            "retrieved_at": "2026-12-20T10:00:00+00:00",
        },
        **changes,
    }
    return EntryV1.model_validate(data)


@dataclass(frozen=True, slots=True)
class Site:
    importer: AppUser
    person: Person
    proposed: Person
    rejected: Person


@pytest.fixture
async def site(session_factory: async_sessionmaker[AsyncSession]) -> Site:
    registry = AppUser(id=UserId(uuid7()), kind=UserKind.BOT, handle="bot:registre", created_at=NOW)
    importer = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.HUMAN,
        handle="importatrice-exemple",
        created_at=NOW,
        roles=(IMPORTER_ROLE,),
    )

    def person(qid: str, status: PersonStatus, name: str) -> Person:
        community = status is not PersonStatus.ACTIVE
        return Person(
            id=PersonId(uuid7()),
            display_name=name,
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.COMMUNITY if community else DataLayer.CURATED,
            wikidata_qid=qid,
            status=status,
            created_by=registry.id if community else None,
        )

    found = Site(
        importer=importer,
        person=person(QID, PersonStatus.ACTIVE, "Personne Fictive"),
        proposed=person("Q100000002", PersonStatus.PROPOSED, "Personne Proposée"),
        rejected=person("Q100000003", PersonStatus.REJECTED, "Personne Refusée"),
    )
    context = ChangeContext(author_id=registry.id, reason="test")
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(registry)
        await uow.users.add(importer)
        await uow.terms.accept(importer.id, TERMS_VERSION, at=NOW)
        for each in (found.person, found.proposed, found.rejected):
            await uow.persons.add(each, context)
        await uow.commit()
    await seed_bot_users(SqlUnitOfWork(session_factory), now=lambda: NOW)
    return found


NEWSPAPER = RegistryPublisher(
    domain="journal-fictif.fr",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
)


def batches(session_factory: async_sessionmaker[AsyncSession], **options: Any) -> ImportBatches:
    return ImportBatches(
        lambda: SqlUnitOfWork(session_factory),
        publishers=RegisteredPublishers([NEWSPAPER]),
        max_quote_chars=3_000,
        max_entries=options.pop("max_entries", 5_000),
        clock=lambda: NOW,
        **options,
    )


async def imported(session_factory: async_sessionmaker[AsyncSession], *entries: EntryV1) -> None:
    """Words made public by the maintainer's import, as `paroles import` writes them."""
    run = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers={NEWSPAPER.domain: NEWSPAPER},
        now=lambda: NOW,
        engine_version="test",
    )
    await run.run(list(enumerate(entries, start=1)), contributor_handle="bot:an")


async def shown_as(
    session_factory: async_sessionmaker[AsyncSession], visibility: Visibility
) -> None:
    """Give every statement stored so far ``visibility``, as a decision would; a public one is
    checked by a person (a press article the maintainer imports waits for one)."""
    async with SqlUnitOfWork(session_factory) as uow:
        for statement_id in await stored_statements(session_factory):
            found = await uow.statements.get(statement_id)
            assert found is not None
            level = (
                VerificationLevel.HUMAN_VERIFIED
                if visibility is Visibility.PUBLIC
                else found.verification_level
            )
            await uow.statements.update(
                replace(found, visibility=visibility, verification_level=level),
                ChangeContext(author_id=found.contributor_id or uuid7(), reason="test"),
            )
        await uow.commit()


async def published(session_factory: async_sessionmaker[AsyncSession], *entries: EntryV1) -> None:
    """Words the site shows: imported by the maintainer, then checked by a person."""
    await imported(session_factory, *entries)
    await shown_as(session_factory, Visibility.PUBLIC)


async def stored_statements(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        return list(await session.scalars(text("SELECT id FROM statement ORDER BY id")))


async def contributions(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        rows = await session.execute(text("SELECT kind, status FROM contribution ORDER BY id"))
        return [tuple(row) for row in rows]


def lines(*entries: EntryV1) -> list[tuple[int, EntryV1]]:
    return list(enumerate(entries, start=1))


# --- a24 ---------------------------------------------------------------------------------------


async def test_a_valid_file_from_an_importer_becomes_one_batch_waiting_for_its_sample(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    other = an_entry(text="Nous rénoverons toutes les écoles du canton avant la rentrée.")
    typed = an_entry(source={"url": "HTTPS://www.journal-fictif.fr/politique/entretien-fictif#q"})

    uploaded = await batches(session_factory).upload(
        site.importer, licence=Licence.CC_BY_4_0, lines=lines(typed, other)
    )

    assert (uploaded.entries, uploaded.skipped) == (2, ())
    batch = uploaded.contribution
    assert (batch.kind, batch.status, batch.contributor_id) == (
        ContributionKind.IMPORT_BATCH,
        ContributionStatus.SUBMITTED,
        site.importer.id,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        stored = await uow.contributions.get(batch.id)
    assert stored == batch
    payload = BatchPayload.read(batch.payload)
    assert payload.licence is Licence.CC_BY_4_0
    assert [line.line for line in payload.lines] == [1, 2]
    # Its page as a reader types it; the words as they were sent.
    assert payload.lines[0].entry.source.url == PAGE
    assert payload.lines[1].entry == other
    assert await stored_statements(session_factory) == []


# --- a25 ---------------------------------------------------------------------------------------


async def test_a_file_with_one_error_is_refused_whole_with_its_report(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    good = an_entry()
    tweet = an_entry(
        text="Une autre phrase inventée pour le test du lot.",
        source={"url": "https://x.com/compte_fictif/status/1", "kind": "social_post"},
    )
    nobody = an_entry(text="Encore une phrase inventée.", person={"wikidata_qid": "Q100000099"})

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(good, tweet, nobody, good)
        )

    found = {(error.line, error.code) for error in refused.value.errors}
    assert found == {
        (2, C.KIND_NOT_IN_BATCH),
        (2, C.X_ADDRESS),
        (3, C.UNKNOWN_PERSON),
        (4, C.REPEATED_IN_FILE),
    }
    assert refused.value.truncated is False
    assert await contributions(session_factory) == []


async def test_a_report_too_long_is_cut_and_says_so(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    nobody = [
        an_entry(text=f"Phrase inventée numéro {n}.", person={"wikidata_qid": "Q100000099"})
        for n in range(5)
    ]

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory, max_errors=3).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(*nobody)
        )

    assert [error.line for error in refused.value.errors] == [1, 2, 3]
    assert refused.value.truncated is True


@pytest.mark.parametrize(("count", "code"), [(0, C.NO_ENTRY), (4, C.TOO_MANY_ENTRIES)])
async def test_a_file_without_entries_or_with_too_many_is_refused(
    session_factory: async_sessionmaker[AsyncSession], site: Site, count: int, code: C
) -> None:
    entries = [an_entry(text=f"Phrase inventée numéro {n}.") for n in range(count)]

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory, max_entries=3).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(*entries)
        )

    assert [(error.line, error.code) for error in refused.value.errors] == [(0, code)]
    assert await contributions(session_factory) == []


# --- a26 ---------------------------------------------------------------------------------------


async def test_an_absent_proposed_or_rejected_person_is_the_same_unknown_person(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    qids = ("Q100000099", site.proposed.wikidata_qid, site.rejected.wikidata_qid)
    entries = [
        an_entry(text=f"Phrase inventée numéro {n}.", person={"wikidata_qid": qid})
        for n, qid in enumerate(qids)
    ]

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(*entries)
        )

    errors = refused.value.errors
    assert [(error.line, error.field, error.code) for error in errors] == [
        (n, "person.wikidata_qid", C.UNKNOWN_PERSON) for n in (1, 2, 3)
    ]
    assert len({error.message for error in errors}) == 1
    assert all(str(qid) not in error.message for qid in qids for error in errors)


# --- a27, a28 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        "never there",
        Visibility.HIDDEN_MODERATED,
        Visibility.REMOVED_LEGAL,
        Visibility.HIDDEN_PENDING,
    ],
)
async def test_the_answer_is_the_same_whether_the_words_were_hidden_removed_held_or_never_there(
    session_factory: async_sessionmaker[AsyncSession], site: Site, words: Any
) -> None:
    if words != "never there":
        await imported(session_factory, an_entry(source={"license": "cc-by-4.0"}))
        await shown_as(session_factory, words)

    uploaded = await batches(session_factory).upload(
        site.importer, licence=Licence.CC_BY_4_0, lines=lines(an_entry())
    )

    assert (uploaded.entries, uploaded.skipped) == (1, ())


async def test_lines_already_public_are_skipped_and_told(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    await published(session_factory, an_entry())
    # The same words, their typography aside, on the same page: already there.
    again = an_entry(text=SAID.upper().replace("É", "E"))
    new = an_entry(text="Nous rénoverons toutes les écoles du canton avant la rentrée.")

    uploaded = await batches(session_factory).upload(
        site.importer, licence=Licence.CC_BY_4_0, lines=lines(new, again)
    )

    assert (uploaded.entries, uploaded.skipped) == (1, (2,))
    payload = BatchPayload.read(uploaded.contribution.payload)
    assert [line.line for line in payload.lines] == [1]
    assert payload.skipped == (2,)


async def test_a_file_whose_lines_are_all_public_already_is_refused(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    await published(session_factory, an_entry())

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(an_entry())
        )

    assert [(error.line, error.code) for error in refused.value.errors] == [(0, C.NO_ENTRY)]


# --- a29, a30 -----------------------------------------------------------------------------------

ELSEWHERE = "https://www.journal-fictif.fr/autre-adresse"


async def test_a_source_known_only_through_hidden_statements_is_answered_as_unknown(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    await imported(
        session_factory, an_entry(source={"external_id": "article-7", "license": "etalab-2.0"})
    )
    await shown_as(session_factory, Visibility.HIDDEN_MODERATED)
    moved = an_entry(source={"url": ELSEWHERE, "external_id": "article-7"})

    uploaded = await batches(session_factory).upload(
        site.importer, licence=Licence.CC_BY_4_0, lines=lines(an_entry(), moved)
    )

    assert uploaded.entries == 2


async def test_a_line_naming_a_known_source_at_another_address_is_an_error(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    await published(
        session_factory,
        an_entry(
            text="Une phrase déjà publiée, inventée.",
            source={"external_id": "article-7", "license": "etalab-2.0"},
        ),
    )
    moved = an_entry(source={"url": ELSEWHERE, "external_id": "article-7"})
    other_licence = an_entry(text="Nous rénoverons toutes les écoles du canton.")

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(moved, other_licence)
        )

    assert [(error.line, error.field, error.code) for error in refused.value.errors] == [
        (1, "source.external_id", C.SOURCE_ELSEWHERE),
        (2, "source.license", C.SOURCE_LICENCE_DIFFERS),
    ]


# Review of the S37a fixes: a page the site shows as a recording is not a text of a batch (its
# words go public with their moment only): told, as the site shows that page.
async def test_a_line_on_a_page_the_site_shows_as_a_recording_is_an_error(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    video = EntryV1.model_validate(
        an_entry(
            text="Une phrase dite devant la caméra, inventée.", source={"kind": "video"}
        ).to_json_dict()
        | {"locator": {"start_ms": 1_000, "end_ms": 5_000}}
    )
    await published(session_factory, video)

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer, licence=Licence.CC_BY_4_0, lines=lines(an_entry())
        )

    assert [(error.line, error.field, error.code) for error in refused.value.errors] == [
        (1, "source.kind", C.SOURCE_KIND_DIFFERS)
    ]


# Review of S37a: the acceptance attaches a line to the source its ID names, so a file never
# gives one ID to two addresses (the later line would go public under the first address).
async def test_one_source_id_at_two_addresses_of_the_file_is_an_error_of_the_later_line(
    session_factory: async_sessionmaker[AsyncSession], site: Site
) -> None:
    first = an_entry(source={"external_id": "seance-42"})
    moved = an_entry(
        text="Nous rénoverons toutes les écoles du canton.",
        source={"url": ELSEWHERE, "external_id": "seance-42"},
    )
    same_page = an_entry(
        text="Les familles auront une réponse avant l'été.", source={"external_id": "seance-42"}
    )
    other_kind = an_entry(
        text="Le conseil votera le budget en mars.",
        source={"url": ELSEWHERE + "-discours", "kind": "speech_text", "external_id": "seance-42"},
    )

    with pytest.raises(BatchRefusedError) as refused:
        await batches(session_factory).upload(
            site.importer,
            licence=Licence.CC_BY_4_0,
            lines=lines(first, moved, same_page, other_kind),
        )

    assert [(error.line, error.field, error.code) for error in refused.value.errors] == [
        (2, "source.external_id", C.SOURCE_ELSEWHERE_IN_FILE)
    ]


# --- a31, and who uploads ------------------------------------------------------------------------


async def test_the_file_is_validated_off_the_event_loop(
    session_factory: async_sessionmaker[AsyncSession],
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    threads: list[threading.Thread] = []
    check: Callable[..., Any] = import_batches.checked_line

    def recorded(*arguments: Any, **named: Any) -> Any:
        threads.append(threading.current_thread())
        return check(*arguments, **named)

    monkeypatch.setattr(import_batches, "checked_line", recorded)

    await batches(session_factory).upload(
        site.importer, licence=Licence.CC_BY_4_0, lines=lines(an_entry())
    )

    assert threads
    assert threading.main_thread() not in threads


@pytest.mark.parametrize("who", ["person", "moderator", "deleted"])
async def test_only_an_importer_uploads(
    session_factory: async_sessionmaker[AsyncSession], site: Site, who: str
) -> None:
    accounts = {
        "person": replace(site.importer, roles=()),
        "moderator": AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="moderatrice",
            created_at=NOW,
            roles=("moderator",),
        ),
        "deleted": replace(site.importer, deleted_at=NOW),
    }

    with pytest.raises(NotAnImporterError):
        await batches(session_factory).upload(
            accounts[who], licence=Licence.CC_BY_4_0, lines=lines(an_entry())
        )

    assert await contributions(session_factory) == []
