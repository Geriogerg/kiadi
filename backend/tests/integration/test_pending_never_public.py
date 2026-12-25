# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nothing waiting for a decision is public (roadmap S20, criterion 2; ADR-0009).

Every route of the application is classified, and every public read is called the same way
before and after content that waits for a decision is added: what a reader gets must not
change, not a word, a count, a date nor the metadata of a source. A route added later fails
``test_every_route_is_classified`` until it is classified here, and is then read here.

The AN fixture sitting (fictional persons, invented words), imported by the import bot, with
the hashing embedder; as the application role.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.routing import iter_route_contexts
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.test_verify_contributions import FakeTweets, article, received

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.sources.an_syceron import SyceronAdapter
from paroles.adapters.sources.registry_files import load_topics
from paroles.adapters.web.extraction import InProcessReader
from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.contributions import Contributions
from paroles.application.embed_passages import EmbedPassages
from paroles.application.entry_writer import EntryWriter
from paroles.application.export_statements import ExportStatements
from paroles.application.import_batches import ImportBatches
from paroles.application.import_statements import ImportStatements
from paroles.application.importer_role import grant_importer
from paroles.application.review_batches import ReviewBatches
from paroles.application.sample_batches import SampleBatches
from paroles.application.verify_contributions import VerifyContributions
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.contributor_tier import TierRule
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.entry_format import EntryV1, Licence
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    PersonStatus,
    SourceKind,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import (
    ContributionId,
    PassageId,
    PersonId,
    SourceId,
    StatementId,
    UserId,
    uuid7,
)
from paroles.domain.person_proposal import PersonProposal
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.segmentation import segment_statement
from paroles.domain.topics import Taxonomy, TopicLabel, TopicMethod
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import (
    AN_NOW,
    AN_PUBLISHERS,
    AN_SITTING,
    HANDLE,
    SITE,
    an_account,
    load_an_sitting,
    settings_of,
)

pytestmark = pytest.mark.integration

BRUNO = "Q100000002"  # speaks twice in the sitting
HYPOTHESIS = "Bruno Exemple reprend la parole et répond"
# Words of the content that waits, each found nowhere else: their presence is a leak.
HELD_TEXT = "Marqueur-en-attente : Bruno Exemple répond encore, des mots retenus pour relecture."
HELD_TITLE = "Titre-en-attente du compte rendu"
HELD_DATE = "1999-01-02"
COMMUNITY_TEXT = (
    "Marqueur-communautaire : Bruno Exemple reprend la parole sur un article en attente."
)
COMMUNITY_URL = "https://en-attente.example.org/article-marqueur"
COMMUNITY_TITLE = "Titre-communautaire-en-attente"
SUBMITTED_TEXT = "Marqueur-soumis : Bruno Exemple répond dans une contribution soumise."
SUBMITTED_URL = "https://soumis.example.org/marqueur"
# What the worker of S21 took: a contribution it held for review (its page kept as evidence),
# and one whose page could not be fetched, waiting to be tried again.
CHECKED_TEXT = "Marqueur-retenu : Bruno Exemple répond dans une contribution relue."
CHECKED_URL = "https://retenu.example.org/marqueur"
CHECKED_TITLE = "Titre-retenu-par-le-verificateur"
RETRY_TEXT = "Marqueur-a-reessayer : Bruno Exemple répond sur une page injoignable."
RETRY_URL = "https://injoignable.example.org/marqueur"
PROPOSED_NAME = "Claire Exemple"  # found by the same search as the sitting's persons
# A person a contributor proposed (S24): an add_person contribution, no person is written.
PERSON_PROPOSAL_NAME = "Dorine Exemple"  # found by the same search, if it leaked
PERSON_PROPOSAL_ROLE = "Marqueur-personne-proposee : maire d'un village fictif."
PERSON_PROPOSAL_URL = "https://personne-proposee.example.org/marqueur"
PERSON_PROPOSAL_QID = "Q987654398"
# Batches of entries an importer uploaded (S37, ADR-0037), one line each: one waiting for its
# sample, one sampled and waiting for a moderator, one refused, one withdrawn by its importer.
BATCH_UPLOADED_TEXT = "Marqueur-lot-envoye : Bruno Exemple répond dans un lot pas encore lu."
BATCH_UPLOADED_URL = "https://lot-envoye.example.org/marqueur"
BATCH_SAMPLED_TEXT = "Marqueur-lot-echantillonne : Bruno Exemple répond dans un lot à décider."
BATCH_SAMPLED_URL = "https://lot-echantillonne.example.org/marqueur"
BATCH_REFUSED_TEXT = "Marqueur-lot-refuse : Bruno Exemple répond dans un lot refusé."
BATCH_REFUSED_URL = "https://lot-refuse.example.org/marqueur"
BATCH_WITHDRAWN_TEXT = "Marqueur-lot-retire : Bruno Exemple répond dans un lot retiré."
BATCH_WITHDRAWN_URL = "https://lot-retire.example.org/marqueur"
# An accepted batch: one line published, one its sample contradicted, left out.
BATCH_PUBLISHED_TEXT = "Bruno Exemple répond dans un lot accepté, une ligne publiée."
BATCH_PUBLISHED_URL = "https://lot-accepte.example.org/publiee"
BATCH_LEFT_OUT_TEXT = "Marqueur-lot-ecarte : Bruno Exemple répond dans une ligne écartée."
BATCH_LEFT_OUT_URL = "https://lot-accepte.example.org/marqueur-ecartee"
BATCH_FACTS = "Des faits inventés pour la décision sur un lot."
BATCH_GROUND = "Un motif inventé pour la décision sur un lot."
MARKERS = (
    PERSON_PROPOSAL_NAME,
    PERSON_PROPOSAL_ROLE,
    PERSON_PROPOSAL_URL,
    PERSON_PROPOSAL_QID,
    HELD_TEXT,
    HELD_TITLE,
    HELD_DATE,
    COMMUNITY_TEXT,
    COMMUNITY_URL,
    COMMUNITY_TITLE,
    SUBMITTED_TEXT,
    SUBMITTED_URL,
    CHECKED_TEXT,
    CHECKED_URL,
    CHECKED_TITLE,
    RETRY_TEXT,
    RETRY_URL,
    PROPOSED_NAME,
    BATCH_UPLOADED_TEXT,
    BATCH_UPLOADED_URL,
    BATCH_SAMPLED_TEXT,
    BATCH_SAMPLED_URL,
    BATCH_REFUSED_TEXT,
    BATCH_REFUSED_URL,
    BATCH_WITHDRAWN_TEXT,
    BATCH_WITHDRAWN_URL,
)
TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
METHOD = TopicMethod(
    taxonomy_version=TAXONOMY.version, embedding_model="test/hashing@1", threshold=0.3
)
# What changes from one call to the next without saying anything about the content.
VOLATILE = frozenset(
    {
        "request_id",
        "instance",
        "query_id",
        "stream_url",
        "result_url",
        "created_at",
        "first_result_ms",
        "total_ms",
    }
)


@dataclass(frozen=True)
class Ids:
    """What the public reads are called with: public content of the sitting."""

    person: PersonId
    statement: StatementId  # Bruno's, on the source the content that waits shares


View = Callable[[httpx.AsyncClient, Ids], Awaitable[Any]]


def normalized(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items() if key not in VOLATILE}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    return value


def answer(response: httpx.Response) -> Any:
    """The status and the body of an answer, without what changes from one call to the next."""
    try:
        body = response.json()
    except json.JSONDecodeError:
        body = response.text
    return response.status_code, normalized(body)


def events(stream: httpx.Response) -> list[Any]:
    """The events of a server-sent stream, their data parsed."""
    found = []
    for block in stream.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            found.append((lines["event"], normalized(json.loads(lines.get("data", "null")))))
    return [stream.status_code, found]


async def _search(client: httpx.AsyncClient, ids: Ids, *, unverifiable: bool) -> Any:
    response = await client.post(
        "/v1/claims/search",
        json={
            "person_id": str(ids.person),
            "hypothesis": HYPOTHESIS,
            "filters": {"include_unverifiable": unverifiable},
        },
    )
    assert response.status_code == 202, response.text
    return response


async def _searched(client: httpx.AsyncClient, ids: Ids) -> Any:
    return [answer(await _search(client, ids, unverifiable=flag)) for flag in (False, True)]


async def _streamed(client: httpx.AsyncClient, ids: Ids) -> Any:
    found = []
    for flag in (False, True):
        query = (await _search(client, ids, unverifiable=flag)).json()
        found.append(events(await client.get(query["stream_url"])))
    return found


async def _result(client: httpx.AsyncClient, ids: Ids) -> Any:
    found = []
    for flag in (False, True):
        query = (await _search(client, ids, unverifiable=flag)).json()
        await client.get(query["stream_url"])
        found.append(answer(await client.get(query["result_url"])))
    return found


async def _timeline(client: httpx.AsyncClient, ids: Ids) -> Any:
    pages, cursor = [], None
    while True:
        params = {"limit": 1} | ({} if cursor is None else {"cursor": cursor})
        response = await client.get(f"/v1/persons/{ids.person}/timeline", params=params)
        pages.append(answer(response))
        cursor = response.json().get("next_cursor") if response.status_code == 200 else None
        if cursor is None:
            return pages


async def _get(client: httpx.AsyncClient, path: str) -> Any:
    return answer(await client.get(path))


# Every public read of the application, as a reader calls it.
PUBLIC_READS: dict[tuple[str, str], View] = {
    ("GET", "/healthz"): lambda client, ids: _get(client, "/healthz"),
    ("GET", "/v1/persons"): lambda client, ids: _get(client, "/v1/persons?q=Exemple"),
    ("GET", "/v1/persons/covered"): lambda client, ids: _get(client, "/v1/persons/covered"),
    ("GET", "/v1/persons/{person_id}"): lambda client, ids: _get(
        client, f"/v1/persons/{ids.person}"
    ),
    ("GET", "/v1/persons/{person_id}/topics"): lambda client, ids: _get(
        client, f"/v1/persons/{ids.person}/topics"
    ),
    ("GET", "/v1/persons/{person_id}/timeline"): _timeline,
    ("GET", "/v1/statements/{statement_id}"): lambda client, ids: _get(
        client, f"/v1/statements/{ids.statement}"
    ),
    ("GET", "/v1/statements/{statement_id}/revisions"): lambda client, ids: _get(
        client, f"/v1/statements/{ids.statement}/revisions"
    ),
    ("POST", "/v1/claims/search"): _searched,
    ("GET", "/v1/claims/{query_id}/stream"): _streamed,
    ("GET", "/v1/claims/{query_id}"): _result,
    ("GET", "/v1/methodology"): lambda client, ids: _get(client, "/v1/methodology"),
    # S24: the profile of the contributor whose contributions then wait.
    ("GET", "/v1/users/{handle}"): lambda client, ids: _get(client, f"/v1/users/{HANDLE}"),
}
# The forms that name public content: they must answer for content that waits as they answer
# for an unknown ID (test_content_that_waits_is_answered_as_unknown).
TARGETED_WRITES = frozenset(
    {("POST", "/v1/reports"), ("POST", "/v1/replies"), ("POST", "/v1/stance-feedback")}
)
# The routes of a signed-in account: they show only the account's own content (its
# contributions: S20, test_api_contributions.py).
SESSION_ROUTES = frozenset(
    {
        ("POST", "/v1/auth/sign-up"),
        ("POST", "/v1/auth/login-link"),
        ("POST", "/v1/auth/session"),
        ("GET", "/v1/auth/session"),
        ("POST", "/v1/auth/logout"),
        ("GET", "/v1/account"),
        ("POST", "/v1/account/terms"),
        ("POST", "/v1/account/export"),
        ("POST", "/v1/account/profile"),
        ("POST", "/v1/account/deletion"),
        ("POST", "/v1/contributions"),
        ("GET", "/v1/contributions"),
        ("GET", "/v1/contributions/{contribution_id}"),
        ("POST", "/v1/contributions/{contribution_id}/withdrawal"),
        ("POST", "/v1/contributions/{contribution_id}/appeal"),
        ("POST", "/v1/persons"),
        ("POST", "/v1/imports"),  # an importer's file of entries (S37)
    }
)
# The routes of a moderator's session (S25): what waits for a decision is read there, by a
# moderator only (test_api_moderation.py).
MODERATION_ROUTES = frozenset(
    {
        ("GET", "/v1/moderation/contributions"),
        ("GET", "/v1/moderation/contributions/{contribution_id}"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/preview"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/approval"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/rejection"),
        ("GET", "/v1/moderation/persons"),
        ("GET", "/v1/moderation/persons/{contribution_id}"),
        ("POST", "/v1/moderation/persons/{contribution_id}/preview"),
        ("POST", "/v1/moderation/persons/{contribution_id}/acceptance"),
        ("POST", "/v1/moderation/persons/{contribution_id}/rejection"),
        ("GET", "/v1/moderation/appeals"),
        ("GET", "/v1/moderation/appeals/{appeal_id}"),
        ("POST", "/v1/moderation/appeals/{appeal_id}/decision"),
        ("GET", "/v1/moderation/reports"),
        ("POST", "/v1/moderation/reports/{report_id}/reading"),
        ("POST", "/v1/moderation/reports/{report_id}/action"),
        ("POST", "/v1/moderation/reports/{report_id}/rejection"),
        ("GET", "/v1/moderation/feedback"),
        ("POST", "/v1/moderation/feedback/{feedback_id}/review"),
        ("GET", "/v1/moderation/queue"),
        # The batches of entries (S37), decided as a whole.
        ("GET", "/v1/moderation/batches"),
        ("GET", "/v1/moderation/batches/{batch_id}"),
        ("GET", "/v1/moderation/batches/{batch_id}/entries"),
        ("POST", "/v1/moderation/batches/{batch_id}/approval"),
        ("POST", "/v1/moderation/batches/{batch_id}/refusal"),
        ("POST", "/v1/moderation/batches/{batch_id}/withdrawal"),
        ("POST", "/v1/moderation/batches/{batch_id}/restoration"),
        ("POST", "/v1/moderation/batches/{batch_id}/upholding"),
        # The entries an import held (S35b), decided one by one.
        ("GET", "/v1/moderation/imports"),
        ("GET", "/v1/moderation/imports/{contribution_id}"),
        ("POST", "/v1/moderation/imports/{contribution_id}/approval"),
        ("POST", "/v1/moderation/imports/{contribution_id}/rejection"),
    }
)
# No content: the API's own documentation, and the metrics (refused without their token).
NO_CONTENT = frozenset(
    {
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/redoc"),
        ("GET", "/metrics"),
    }
)


def _routes(settings: Settings) -> set[tuple[str, str]]:
    return {
        (method, context.path)
        for context in iter_route_contexts(create_app(settings).routes)
        for method in context.methods or ()
        if method != "HEAD"
    }


# S20-T1: a route nobody classified could show what waits for a decision; the test that reads
# every public route reads exactly PUBLIC_READS.
def test_every_route_is_classified() -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
    )

    assert _routes(settings) == (
        set(PUBLIC_READS) | TARGETED_WRITES | SESSION_ROUTES | MODERATION_ROUTES | NO_CONTENT
    )


# --- The sitting, and what then waits ---------------------------------------------------------


def _entries(persons: dict[str, Person]) -> list[EntryV1]:
    speakers = {person.an_actor_ref: person for person in persons.values() if person.an_actor_ref}
    return list(SyceronAdapter(speakers, retrieved_at=AN_NOW).sitting(AN_SITTING.read_bytes()))


async def _sitting(session_factory: async_sessionmaker[AsyncSession], embedder: Any) -> Ids:
    """The AN sitting, imported, embedded and with topics; Bruno's first statement."""
    ids = await load_an_sitting(session_factory)
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()
    async with SqlUnitOfWork(session_factory) as uow:
        bruno = await uow.persons.get_by_wikidata_qid(BRUNO)
        assert bruno is not None
        await uow.topics.sync(TAXONOMY)
        await uow.topics.record_method(METHOD)
        await uow.commit()
    await _label_every_passage(session_factory)
    # The contributor whose contributions will wait: their profile is read before and after.
    await an_account(session_factory)
    return Ids(person=bruno.id, statement=ids["9000012"])


async def _label_every_passage(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Every passage gets a topic, those that wait too: a count that let them in would grow."""
    async with session_factory() as session:
        passages = list(await session.scalars(text("SELECT id FROM passage")))
    async with SqlUnitOfWork(session_factory) as uow:
        labels = {PassageId(passage): [TopicLabel("ecole", 0.8)] for passage in passages}
        await uow.topics.store(METHOD.version, labels)
        await uow.commit()


@dataclass(frozen=True)
class Waiting:
    """The IDs of what waits for a decision."""

    statements: tuple[StatementId, ...]
    passages: tuple[PassageId, ...]
    person: PersonId
    contributions: tuple[ContributionId, ...]


async def _held_by_the_import(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Two entries of the sitting's own source that the import holds for review (their publisher
    is not in the registry): a new statement, and a correction of a public one."""
    async with SqlUnitOfWork(session_factory) as uow:
        persons = {
            qid: person
            for qid in ("Q100000001", BRUNO, "Q100000003")
            if (person := await uow.persons.get_by_wikidata_qid(qid)) is not None
        }
    entries = {entry.provenance.source_record_id: entry for entry in _entries(persons)}
    unknown_publisher = {"title": HELD_TITLE, "publisher_domain": "inconnu.example"}
    new = entries["9000012"].model_copy(
        update={
            "text": HELD_TEXT,
            "source": entries["9000012"].source.model_copy(update=unknown_publisher),
            "provenance": entries["9000012"].provenance.model_copy(
                update={"source_record_id": "9000099"}
            ),
        }
    )
    correction = EntryV1.model_validate(
        entries["9000017"].to_json_dict()
        | {"spoken_at": HELD_DATE}
        | {
            "source": entries["9000017"].source.model_dump(mode="json", exclude_none=True)
            | unknown_publisher
        }
    )
    importer = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers=AN_PUBLISHERS,
        now=lambda: AN_NOW,
        engine_version="test",
    )
    report = await importer.run([(1, new), (2, correction)], contributor_handle="bot:an")
    assert report.held_for_review == 2, report  # what the seeding means to write


class _Pages:
    """The pages the worker asks for, as set up; no network."""

    def __init__(self, answers: dict[str, FetchedPage | FetchFailure]) -> None:
        self._answers = answers

    async def fetch(self, url: str) -> FetchedPage | FetchFailure:
        return self._answers[url]


def _page_without_the_words() -> str:
    """A page long enough to be read in full, where the words sent are not."""
    filler = "".join(
        f"<p>La commission a lu le rapport annuel ligne par ligne, sans rien conclure ({n}).</p>"
        for n in range(20)
    )
    return (
        f"<!doctype html><html lang='fr'><head><title>{CHECKED_TITLE}</title></head><body>"
        f"<main><article><h1>{CHECKED_TITLE}</h1>"
        f"<p>« Nous verrons cela plus tard », a dit un autre orateur.</p>{filler}"
        "</article></main></body></html>"
    )


async def _checked_by_the_worker(
    session_factory: async_sessionmaker[AsyncSession],
    contributor: Any,
    person: Person,
    folder: Path,
) -> tuple[ContributionId, ...]:
    """Two contributions the worker takes (S21): it holds one for review, its page kept as
    evidence, and cannot fetch the page of the other, which waits to be tried again."""
    contributions = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000)
    sent = [
        await contributions.submit(
            contributor,
            person_id=person.id,
            proposal=StatementProposal(
                text=said, language="fr", source_url=url, source_kind=SourceKind.PRESS_ARTICLE
            ),
        )
        for said, url in ((CHECKED_TEXT, CHECKED_URL), (RETRY_TEXT, RETRY_URL))
    ]
    page = _page_without_the_words()
    pages = _Pages(
        {
            CHECKED_URL: FetchedPage(
                final_url=CHECKED_URL,
                status=200,
                content_type="text/html",
                text=page,
                body=page.encode(),
                fetched_at=datetime.now(UTC),
            ),
            RETRY_URL: FetchFailure(FetchOutcome.TRANSIENT, "http_503"),
        }
    )
    worker = VerifyContributions(
        lambda: SqlUnitOfWork(session_factory),
        fetcher=pages,
        tweets=FakeTweets(),
        reader=InProcessReader(),
        snapshots=FileSnapshotStore(folder),
        publishers=RegisteredPublishers(()),
        writer=EntryWriter(publishers={}),
        policy=RetryPolicy(),
        tier_rule=TierRule(),
        work_timeout_s=30,
        engine_version="test",
        clock=lambda: datetime.now(UTC),
    )
    held, retried = (view.contribution.id for view in sent)
    done = await worker.run_once()
    # What the seeding means to leave: a contribution held with its evidence, one to retry.
    assert [(each.contribution_id, each.outcome) for each in done] == [
        (held, "awaiting_review"),
        (retried, "retry"),
    ]
    async with SqlUnitOfWork(session_factory) as uow:
        assert await uow.evidence.get(held) is not None
    return held, retried


def _batch_entry(said: str, url: str) -> EntryV1:
    """A line of a batch: Bruno's words on a page of a fictional newspaper."""
    return EntryV1.model_validate(
        {
            "format": "paroles.statement/1",
            "person": {"wikidata_qid": BRUNO},
            "text": said,
            "language": "fr",
            "source": {"url": url, "kind": "press_article", "license": "cc-by-4.0"},
            "attribution": {"method": "manual"},
            "provenance": {
                "adapter": "tableur-fictif",
                "adapter_version": "1",
                "retrieved_at": "2026-12-16T10:00:00+00:00",
            },
        }
    )


class _Batches:
    """The upload, the worker that samples, and the desk of the batches (S37), on pages set up:
    each page holds the words of its line, unless it is told otherwise."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], pages: dict[str, str]
    ) -> None:
        self._uow = lambda: SqlUnitOfWork(session_factory)
        self._pages = pages
        self.moderator = AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="modo-exemple",
            created_at=datetime.now(UTC),
            roles=("moderator",),
        )

    async def open(self) -> "_Batches":
        await grant_importer(self._uow(), HANDLE)
        async with self._uow() as uow:
            await uow.users.add(self.moderator)
            await uow.commit()
        return self

    async def importer(self) -> AppUser:
        async with self._uow() as uow:
            found = await uow.users.get_by_handle(HANDLE)
        assert found is not None
        return found

    async def upload(self, *lines: tuple[str, str]) -> ContributionId:
        batch = await ImportBatches(
            self._uow,
            publishers=RegisteredPublishers(()),
            max_quote_chars=3000,
            max_entries=5000,
            limit=10,
        ).upload(
            await self.importer(),
            licence=Licence.CC_BY_4_0,
            lines=[(n, _batch_entry(said, url)) for n, (said, url) in enumerate(lines, 1)],
        )
        return batch.contribution.id

    async def sample(self) -> None:
        pages = {url: received(url, article(said)) for url, said in self._pages.items()}
        await SampleBatches(
            self._uow,
            fetcher=_Pages(dict(pages)),
            reader=InProcessReader(),
            publishers=RegisteredPublishers(()),
            policy=RetryPolicy(),
            sample_size=20,
            work_timeout_s=30,
            engine_version="test",
            clock=lambda: datetime.now(UTC),
        ).run_once()

    def desk(self) -> ReviewBatches:
        return ReviewBatches(
            self._uow,
            writer=EntryWriter(publishers={}),
            engine_version="test",
            clock=lambda: datetime.now(UTC),
        )

    async def withdraw(self, batch_id: ContributionId) -> None:
        await Contributions(self._uow, max_quote_chars=3000).withdraw(
            await self.importer(), batch_id
        )


async def _waiting_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[ContributionId, ...]:
    """Four batches of one line (S37): sampled and waiting for a moderator, refused, waiting
    for its sample, withdrawn by its importer. None of them writes a statement."""
    batches = await _Batches(
        session_factory,
        {BATCH_SAMPLED_URL: BATCH_SAMPLED_TEXT, BATCH_REFUSED_URL: BATCH_REFUSED_TEXT},
    ).open()
    sampled = await batches.upload((BATCH_SAMPLED_TEXT, BATCH_SAMPLED_URL))
    refused = await batches.upload((BATCH_REFUSED_TEXT, BATCH_REFUSED_URL))
    await batches.sample()
    await batches.desk().refuse(batches.moderator, refused, facts=BATCH_FACTS, ground=BATCH_GROUND)
    uploaded = await batches.upload((BATCH_UPLOADED_TEXT, BATCH_UPLOADED_URL))
    withdrawn = await batches.upload((BATCH_WITHDRAWN_TEXT, BATCH_WITHDRAWN_URL))
    await batches.withdraw(withdrawn)
    async with session_factory() as session:
        statuses = await session.execute(
            text("SELECT status FROM contribution WHERE kind = 'import_batch' ORDER BY id")
        )
        # What the seeding means to leave.
        assert [row.status for row in statuses] == [
            "awaiting_review",
            "rejected",
            "submitted",
            "withdrawn",
        ]
    return sampled, refused, uploaded, withdrawn


async def _waiting(session_factory: async_sessionmaker[AsyncSession], folder: Path) -> Waiting:
    """Add everything that waits for a decision, after the first reading."""
    await _held_by_the_import(session_factory)
    async with SqlUnitOfWork(session_factory) as uow:
        contributor = await uow.users.get_by_handle(HANDLE)
    assert contributor is not None
    now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    context = ChangeContext(author_id=contributor.id, reason="test")
    async with SqlUnitOfWork(session_factory) as uow:
        bruno = await uow.persons.get_by_wikidata_qid(BRUNO)
        assert bruno is not None
        # A community statement held for review, on a source of its own.
        source = Source(
            id=SourceId(uuid7()),
            kind=SourceKind.PRESS_ARTICLE,
            canonical_url=COMMUNITY_URL,
            layer=DataLayer.COMMUNITY,
            origin=OriginKind.CONTRIBUTION,
            title=COMMUNITY_TITLE,
            license="all-rights-reserved",
        )
        await uow.sources.add(source, context)
        held = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=contributor.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={"text": COMMUNITY_TEXT, "source": {"url": COMMUNITY_URL}},
            created_at=now,
            status=ContributionStatus.AWAITING_REVIEW,
        )
        await uow.contributions.add(held)
        statement = await uow.statements.add(
            Statement(
                id=StatementId(uuid7()),
                source_id=source.id,
                person_id=bruno.id,
                text=COMMUNITY_TEXT,
                language="fr",
                layer=DataLayer.COMMUNITY,
                verification_level=VerificationLevel.PENDING,
                visibility=Visibility.HIDDEN_PENDING,
                contribution_id=held.id,
                contributor_id=contributor.id,
            ),
            ChangeContext(author_id=contributor.id, reason="test", contribution_id=held.id),
        )
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        # A person proposed without a Wikidata ID, not reviewed yet.
        proposed = Person(
            id=PersonId(uuid7()),
            display_name=PROPOSED_NAME,
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.COMMUNITY,
            status=PersonStatus.PROPOSED,
            created_by=contributor.id,
        )
        await uow.persons.add(proposed, context)
        await uow.commit()
    checked = await _checked_by_the_worker(session_factory, contributor, bruno, folder)
    # A contribution just submitted, as a contributor submits it (S20): it waits for its checks.
    await Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000).submit(
        contributor,
        person_id=bruno.id,
        proposal=StatementProposal(
            text=SUBMITTED_TEXT,
            language="fr",
            source_url=SUBMITTED_URL,
            source_kind=SourceKind.PRESS_ARTICLE,
        ),
    )
    # A person proposed by a contributor (S24): it waits for a moderator.
    await Contributions(
        lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000
    ).propose_person(
        contributor,
        PersonProposal(
            name=PERSON_PROPOSAL_NAME,
            public_role=PERSON_PROPOSAL_ROLE,
            source_url=PERSON_PROPOSAL_URL,
            wikidata_qid=PERSON_PROPOSAL_QID,
        ),
    )
    batches = await _waiting_batches(session_factory)
    await _label_every_passage(session_factory)
    async with session_factory() as session:
        hidden = list(
            await session.execute(
                text("SELECT id, statement_id FROM passage WHERE visibility <> 'public'")
            )
        )
    return Waiting(
        statements=tuple(sorted({StatementId(row.statement_id) for row in hidden})),
        passages=tuple(PassageId(row.id) for row in hidden),
        person=proposed.id,
        contributions=(*checked, *batches),
    )


# --- Reading -----------------------------------------------------------------------------------


@pytest.fixture
def app_factory(migrated_url: str, app_url: str, recording_mailer: Any) -> Callable[..., Any]:
    def build(embedder: Any) -> Any:
        settings = settings_of(
            migrated_url, app_url, claim_rate_limit=1000, claim_min_statement_words=0
        )
        return create_app(
            settings, claims=ClaimModels(embedder=embedder), mailer=recording_mailer()
        )

    return build


async def _read_everything(app: Any, ids: Ids) -> dict[tuple[str, str], Any]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers={"Origin": SITE}
    ) as client:
        return {route: await view(client, ids) for route, view in PUBLIC_READS.items()}


async def _exported(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    written: list[Any] = []
    await ExportStatements(lambda: SqlUnitOfWork(session_factory)).run(written.append)
    return written


# S20-T2 (criterion 2): every public read, and the export, give the same answer before and after
# content that waits for a decision is added: its words, its counts, its dates and the changes
# it carries for a shared source stay out.
async def test_content_that_waits_never_reaches_a_public_read(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    app_factory: Callable[..., Any],
    tmp_path: Path,
) -> None:
    embedder = hashing_embedder()
    ids = await _sitting(session_factory, embedder)
    app = app_factory(embedder)
    try:
        before = await _read_everything(app, ids)
        exported_before = await _exported(session_factory)
        waiting = await _waiting(session_factory, tmp_path)
        after = await _read_everything(app, ids)
        exported_after = await _exported(session_factory)
    finally:
        await app.state.engine.dispose()

    # The reads show something: a public twin of what waits is there.
    shown = json.dumps(list(before.values()), ensure_ascii=False)
    for public in ("Bruno Exemple répond", "Compte rendu de la première séance", "ecole"):
        assert public in shown, public
    assert len(exported_before) == 4
    assert waiting.statements
    assert waiting.passages
    async with session_factory() as session:
        submitted = await session.execute(
            text(
                "SELECT kind, coalesce(payload->>'text', payload->>'name'),"
                " payload->'source'->>'url' FROM contribution"
                " WHERE status = 'submitted' ORDER BY id"
            )
        )
        assert [tuple(row) for row in submitted] == [
            ("add_statement", RETRY_TEXT, RETRY_URL),
            ("add_statement", SUBMITTED_TEXT, SUBMITTED_URL),
            ("add_person", PERSON_PROPOSAL_NAME, PERSON_PROPOSAL_URL),
            ("import_batch", None, None),  # its lines are in its entries
        ]
    # Nothing changed for a reader.
    for route in PUBLIC_READS:
        assert after[route] == before[route], route
    assert exported_after == exported_before
    leaked = json.dumps([list(after.values()), exported_after], ensure_ascii=False)
    assert [marker for marker in MARKERS if marker in leaked] == []


# S37-a69 (criterion 1): a batch accepted publishes the lines it may, and only those: a line its
# sample contradicted is left out, and no public read nor the export ever shows its words.
async def test_the_lines_an_acceptance_leaves_out_never_reach_a_public_read(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    app_factory: Callable[..., Any],
) -> None:
    embedder = hashing_embedder()
    ids = await _sitting(session_factory, embedder)
    batches = await _Batches(
        session_factory,
        {
            BATCH_PUBLISHED_URL: BATCH_PUBLISHED_TEXT,
            BATCH_LEFT_OUT_URL: "Bruno Exemple a dit tout autre chose ce jour-là.",
        },
    ).open()
    batch_id = await batches.upload(
        (BATCH_PUBLISHED_TEXT, BATCH_PUBLISHED_URL),
        (BATCH_LEFT_OUT_TEXT, BATCH_LEFT_OUT_URL),
    )
    await batches.sample()
    accepted = await batches.desk().accept(
        batches.moderator, batch_id, facts=BATCH_FACTS, ground=BATCH_GROUND
    )
    await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()
    await _label_every_passage(session_factory)
    app = app_factory(embedder)
    try:
        after = await _read_everything(app, ids)
        exported = await _exported(session_factory)
    finally:
        await app.state.engine.dispose()

    assert (accepted.statements, accepted.left_out) == (1, 1)
    shown = json.dumps([list(after.values()), exported], ensure_ascii=False)
    assert BATCH_PUBLISHED_TEXT in shown
    assert BATCH_LEFT_OUT_TEXT not in shown
    assert BATCH_LEFT_OUT_URL not in shown
    async with session_factory() as session:
        written = await session.scalar(
            text("SELECT count(*) FROM statement WHERE text = :said"), {"said": BATCH_LEFT_OUT_TEXT}
        )
    assert written == 0


async def _asked_about(client: httpx.AsyncClient, waiting: Waiting, target: Any) -> list[Any]:
    """Every answer a reader gets when naming ``target``: a statement, a passage or a person."""
    query = (
        await client.post(
            "/v1/claims/search",
            json={"person_id": str(waiting.person), "hypothesis": HYPOTHESIS},
        )
    ).json()
    report = {
        "category": "not_a_quote",
        "explanation": "Ce passage ne correspond pas a la source citee.",
        "good_faith": True,
    }
    return [
        answer(await client.get(f"/v1/statements/{target}")),
        answer(await client.get(f"/v1/statements/{target}/revisions")),
        answer(await client.get(f"/v1/persons/{target}")),
        answer(await client.get(f"/v1/persons/{target}/topics")),
        answer(await client.get(f"/v1/persons/{target}/timeline")),
        answer(
            await client.post(
                "/v1/claims/search", json={"person_id": str(target), "hypothesis": HYPOTHESIS}
            )
        ),
        answer(
            await client.post(
                "/v1/reports",
                json=report | {"target_type": "statement", "target_id": str(target)},
            )
        ),
        answer(
            await client.post(
                "/v1/reports", json=report | {"target_type": "passage", "target_id": str(target)}
            )
        ),
        answer(
            await client.post(
                "/v1/replies",
                json={
                    "statement_id": str(target),
                    "requester_name": "Camille Temoin",
                    "requester_capacity": "person",
                    "requester_email": "camille.temoin@example.org",
                    "text": "Une reponse fictive.",
                },
            )
        ),
        answer(
            await client.post(
                "/v1/stance-feedback",
                json={
                    "query_id": query.get("query_id", str(uuid4())),
                    "passage_id": str(target),
                    "suggested_label": "supports",
                },
            )
        ),
    ]


# S20-T2 (criterion 2): a statement, a passage or a person that waits for a decision is answered
# as an unknown ID by every route that takes an ID, the forms included.
async def test_content_that_waits_is_answered_as_unknown(
    session_factory: async_sessionmaker[AsyncSession],
    hashing_embedder: Any,
    migrated_url: str,
    app_url: str,
    recording_mailer: Any,
    *,
    tmp_path: Path,
) -> None:
    embedder = hashing_embedder()
    await _sitting(session_factory, embedder)
    waiting = await _waiting(session_factory, tmp_path)
    settings = settings_of(
        migrated_url,
        app_url,
        claim_rate_limit=1000,
        claim_min_statement_words=0,
        report_rate_limit=1000,
    )
    app = create_app(settings, claims=ClaimModels(embedder=embedder), mailer=recording_mailer())
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Origin": SITE},
        ) as client:
            unknown = await _asked_about(client, waiting, uuid4())
            named = {
                target: await _asked_about(client, waiting, target)
                for target in (
                    *waiting.statements,
                    *waiting.passages,
                    waiting.person,
                    *waiting.contributions,
                )
            }
    finally:
        await app.state.engine.dispose()

    assert {status for status, _ in unknown} <= {404, 422}, unknown
    for target, answers in named.items():
        assert answers == unknown, target
