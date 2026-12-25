# SPDX-License-Identifier: AGPL-3.0-or-later
"""The profile of a person through the API (roadmap S14): their themes, their timeline and how
much of them the corpus holds.

Fictional persons and invented words, written as the application role; the synthetic taxonomy
of ``tests/fixtures/topics``.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.profile import spoken_bound_query, timeline_query
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.registry_files import load_topics
from paroles.api.app import create_app
from paroles.domain.entities import (
    AppUser,
    Contribution,
    Person,
    Publisher,
    Source,
    Statement,
)
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    DatePrecision,
    OriginKind,
    PersonKind,
    PersonStatus,
    PublisherKind,
    SourceKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import PassageId, PersonId, PublisherId, SourceId, StatementId, uuid7
from paroles.domain.profile import TimelineCursor, TimelineFilters
from paroles.domain.segmentation import segment_statement
from paroles.domain.topics import Taxonomy, TopicLabel, TopicMethod
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

from .conftest import as_recording

pytestmark = pytest.mark.integration

TAXONOMY = Taxonomy(load_topics(Path(__file__).parents[1] / "fixtures" / "topics" / "topics.yaml"))
METHOD = TopicMethod(
    taxonomy_version=TAXONOMY.version, embedding_model="test/hashing@1", threshold=0.3
)
NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)

SCHOOL = "Sur le point numéro {n}, l'école primaire du village doit garder toutes ses classes."
PENSIONS = "Sur le point numéro {n}, les pensions des anciens ouvriers doivent suivre les prix."
# Twelve sentences of fourteen words fill a passage: the first is about schools, the second
# about pensions.
TWO_PASSAGES = " ".join(
    [SCHOOL.format(n=n) for n in range(1, 13)] + [PENSIONS.format(n=n) for n in range(1, 13)]
)


def day(year: int, month: int = 1, day_: int = 1) -> datetime:
    return datetime(year, month, day_, 12, 0, tzinfo=UTC)


@dataclass
class Profile:
    """The fictional corpus: Camille's statements by name, and who else is there."""

    camille: Person
    david: Person
    silent: Person
    proposed: Person
    statements: dict[str, StatementId] = field(default_factory=dict)
    passages: dict[str, list[PassageId]] = field(default_factory=dict)

    def ids(self, *names: str) -> list[str]:
        return [str(self.statements[name]) for name in names]

    def newest_first(self, *names: str) -> list[str]:
        """Statements of the same moment, as the timeline lists them: the latest ID first."""
        return sorted(self.ids(*names), reverse=True)


def _person(name: str, qid: str | None, **fields: Any) -> Person:
    return Person(
        id=PersonId(uuid7()),
        display_name=name,
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=qid,
        **fields,
    )


@pytest.fixture
async def profile(session_factory: async_sessionmaker[AsyncSession]) -> Profile:
    corpus = Profile(
        camille=_person("Camille Exemple", "Q900010"),
        david=_person("David Exemple", "Q900011"),
        silent=_person("Sacha Exemple", "Q900012"),
        proposed=_person("Paule Exemple", None, status=PersonStatus.PROPOSED),
    )
    author = AppUser(id=uuid7(), kind=UserKind.BOT, handle="bot:exemple", created_at=NOW)
    context = ChangeContext(author_id=author.id, reason="test")
    publisher = Publisher(
        id=PublisherId(uuid7()),
        name="Assemblée fictive",
        domain="assemblee.example",
        kind=PublisherKind.PARLIAMENT,
        trust_tier=TrustTier.OFFICIAL,
    )
    sitting = Source(
        id=SourceId(uuid7()),
        kind=SourceKind.PARLIAMENT_RECORD,
        canonical_url="https://assemblee.example/seances/1",
        title="Séance fictive du 10 mars 2026",
        layer=DataLayer.CURATED,
        origin=OriginKind.BULK_IMPORT,
        publisher_id=publisher.id,
        external_id="seance-1",
    )
    speech = Source(
        id=SourceId(uuid7()),
        kind=SourceKind.SPEECH_TEXT,
        canonical_url="https://discours.example/2025/ecoles",
        layer=DataLayer.CURATED,
        origin=OriginKind.BULK_IMPORT,
        external_id="discours-1",
    )
    contribution = Contribution(
        id=uuid7(),
        contributor_id=author.id,
        kind=ContributionKind.ADD_STATEMENT,
        payload={},
        created_at=NOW,
        status=ContributionStatus.PUBLISHED,
    )
    # name: (person, source, words, when, precision, themes of each passage)
    said: dict[str, tuple[Person, Source, str, datetime | None, DatePrecision | None, Any]] = {
        "pensions": (
            corpus.camille,
            sitting,
            "Je demande que les petites pensions suivent enfin la hausse des prix.",
            day(2026, 3, 10),
            DatePrecision.DAY,
            [["retraites"]],
        ),
        "hospital": (
            corpus.camille,
            sitting,
            "Notre hôpital ne peut pas perdre son service d'urgences la nuit.",
            day(2026, 3, 10),
            DatePrecision.DAY,
            [["sante"]],
        ),
        "long": (
            corpus.camille,
            speech,
            TWO_PASSAGES,
            day(2025, 11, 2),
            DatePrecision.DAY,
            [["ecole"], ["retraites"]],
        ),
        "year": (
            corpus.camille,
            sitting,
            "Les frais de découvert pèsent sur les malades qui ne peuvent plus travailler.",
            datetime(2024, 1, 1, tzinfo=UTC),  # a year is stored as its first instant
            DatePrecision.YEAR,
            [["banques", "sante"]],
        ),
        "undated": (
            corpus.camille,
            sitting,
            "Je remercie les agents de la mairie pour leur accueil ce matin.",
            None,
            None,
            [[]],
        ),
        "undated-energy": (
            corpus.camille,
            sitting,
            "Le prix de l'électricité doit rester lisible pour chaque foyer.",
            None,
            None,
            [["energie"]],
        ),
        "hidden": (
            corpus.camille,
            sitting,
            "Les pensions de réversion méritent un débat à part entière.",
            day(2026, 4, 1),
            DatePrecision.DAY,
            [["retraites"]],
        ),
        "unverifiable": (
            corpus.camille,
            sitting,
            "Les cotisations de retraite des artisans sont trop lourdes.",
            day(2026, 2, 1),
            DatePrecision.DAY,
            [["retraites"]],
        ),
        "david": (
            corpus.david,
            sitting,
            "Je défends le départ à la retraite anticipé des carrières longues.",
            day(2026, 1, 5),
            DatePrecision.DAY,
            [["retraites"]],
        ),
    }
    uow = SqlUnitOfWork(session_factory)
    labels: dict[PassageId, list[TopicLabel]] = {}
    async with uow:
        await uow.users.add(author)
        for person in (corpus.camille, corpus.david, corpus.silent, corpus.proposed):
            await uow.persons.add(person, context)
        await uow.publishers.add(publisher, context)
        await uow.sources.add(sitting, context)
        await uow.sources.add(speech, context)
        await uow.contributions.add(contribution)
        for name, (person, source, words, when, precision, themes) in said.items():
            statement = await uow.statements.add(
                Statement(
                    id=StatementId(uuid7()),
                    source_id=source.id,
                    person_id=person.id,
                    text=words,
                    language="fr",
                    layer=DataLayer.CURATED,
                    verification_level=VerificationLevel.OFFICIAL,
                    visibility=Visibility.PUBLIC,
                    contribution_id=contribution.id,
                    contributor_id=author.id,
                    spoken_at=when,
                    spoken_at_precision=precision,
                ),
                context,
            )
            passages = segment_statement(statement)
            assert len(passages) == len(themes), name
            await uow.passages.replace_for_statement(statement.id, passages)
            corpus.statements[name] = statement.id
            corpus.passages[name] = [passage.id for passage in passages]
            for passage, slugs in zip(passages, themes, strict=True):
                labels[passage.id] = [TopicLabel(slug, 0.8) for slug in slugs]
        await uow.topics.sync(TAXONOMY)
        await uow.topics.record_method(METHOD)
        await uow.topics.store(METHOD.version, labels)
        # Labelled while public, then taken away: nothing of them may show.
        for name, change in (
            ("hidden", {"visibility": Visibility.HIDDEN_MODERATED}),
            ("unverifiable", {"verification_level": VerificationLevel.UNVERIFIABLE}),
        ):
            stored = await uow.statements.get(corpus.statements[name])
            assert stored is not None
            await uow.statements.update(replace(stored, **change), context)
        await uow.commit()
    return corpus


@pytest.fixture
async def client(migrated_url: str, app_url: str) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        _env_file=None, env="test", database_url=migrated_url, app_database_url=app_url
    )
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await app.state.engine.dispose()


async def timeline(client: httpx.AsyncClient, person: Person, **params: Any) -> dict[str, Any]:
    response = await client.get(f"/v1/persons/{person.id}/timeline", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def listed(body: dict[str, Any]) -> list[str]:
    return [item["statement_id"] for item in body["items"]]


# S36-1: the directory of the site. Camille has six statements a reader finds (one more is
# hidden, one is unverifiable), David one; Sacha has none and Paule is only proposed.
async def test_the_covered_persons_are_listed_with_what_a_search_finds_of_them(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    response = await client.get("/v1/persons/covered")

    assert response.status_code == 200, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    body = response.json()
    assert [(item["display_name"], item["statements"]) for item in body["persons"]] == [
        ("Camille Exemple", 6),
        ("David Exemple", 1),
    ]
    assert body["total"] == 2
    assert body["persons"][0] == {
        "id": str(profile.camille.id),
        "display_name": "Camille Exemple",
        "wikidata_qid": "Q900010",
        "party": None,
        "statements": 6,
    }
    # The same count as on their profile.
    card = (await client.get(f"/v1/persons/{profile.camille.id}")).json()
    assert card["coverage"]["statements"] == 6


# S36-1
async def test_the_covered_persons_are_cut_at_the_limit_and_the_total_says_so(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    body = (await client.get("/v1/persons/covered", params={"limit": 1})).json()

    assert [item["display_name"] for item in body["persons"]] == ["Camille Exemple"]
    assert body["total"] == 2


# S36-1
async def test_a_person_whose_last_statement_is_hidden_is_no_longer_covered(
    client: httpx.AsyncClient, profile: Profile, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    uow = SqlUnitOfWork(session_factory)
    async with uow:
        bot = await uow.users.get_by_handle("bot:exemple")
        only = await uow.statements.get(profile.statements["david"])
        assert bot is not None
        assert only is not None
        await uow.statements.update(
            replace(only, visibility=Visibility.HIDDEN_MODERATED),
            ChangeContext(author_id=bot.id, reason="test"),
        )
        await uow.commit()

    body = (await client.get("/v1/persons/covered")).json()

    assert [item["display_name"] for item in body["persons"]] == ["Camille Exemple"]
    assert body["total"] == 1


# S36-1
async def test_no_statement_at_all_covers_nobody(client: httpx.AsyncClient) -> None:
    assert (await client.get("/v1/persons/covered")).json() == {"persons": [], "total": 0}


# S36-2: "covered" is no person's ID, and a limit out of bounds is refused.
@pytest.mark.parametrize("limit", ["0", "201", "beaucoup"])
async def test_a_limit_out_of_bounds_is_refused(client: httpx.AsyncClient, limit: str) -> None:
    response = await client.get("/v1/persons/covered", params={"limit": limit})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert "limit" in response.text


# S14-T39, T40
async def test_topics_of_a_person_with_their_passage_counts(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    response = await client.get(f"/v1/persons/{profile.camille.id}/topics")
    silent = await client.get(f"/v1/persons/{profile.silent.id}/topics")

    assert response.status_code == 200, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    topics = response.json()["topics"]
    # The most present first; the same count, by label whatever the accents.
    assert [(topic["slug"], topic["passages"]) for topic in topics] == [
        ("retraites", 2),
        ("sante", 2),
        ("banques", 1),
        ("ecole", 1),
        ("energie", 1),
    ]
    assert topics[0]["label"] == "Retraites"
    assert topics[0]["definition"].startswith("L'âge légal de départ à la retraite")
    assert silent.json() == {"topics": []}


# S14-T40
async def test_hidden_or_unverifiable_passages_are_not_counted(
    client: httpx.AsyncClient, profile: Profile, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    # Without the hidden and the unverifiable statements, pensions would count 4 passages.
    before = (await client.get(f"/v1/persons/{profile.camille.id}/topics")).json()["topics"]
    uow = SqlUnitOfWork(session_factory)
    async with uow:
        bot = await uow.users.get_by_handle("bot:exemple")
        hospital = await uow.statements.get(profile.statements["hospital"])
        assert bot is not None
        assert hospital is not None
        await uow.statements.update(
            replace(hospital, visibility=Visibility.REMOVED_LEGAL),
            ChangeContext(author_id=bot.id, reason="test"),
        )
        await uow.commit()

    after = (await client.get(f"/v1/persons/{profile.camille.id}/topics")).json()["topics"]

    assert {topic["slug"]: topic["passages"] for topic in before}["retraites"] == 2
    assert {topic["slug"]: topic["passages"] for topic in after}["sante"] == 1


# S14-T41
async def test_topics_of_an_unknown_or_inactive_person_is_404(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    for person_id in (uuid7(), profile.proposed.id):
        for page in ("topics", "timeline"):
            response = await client.get(f"/v1/persons/{person_id}/{page}")

            assert response.status_code == 404, page
            assert response.headers["content-type"] == "application/problem+json"
    assert (await client.get("/v1/persons/not-an-id/timeline")).status_code == 422


# S14-T42
async def test_timeline_lists_statements_newest_first_with_source_and_topics(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    response = await client.get(f"/v1/persons/{profile.camille.id}/timeline")

    assert response.status_code == 200, response.text
    assert response.headers["x-robots-tag"] == "noindex"
    body = response.json()
    assert listed(body) == [
        *profile.newest_first("pensions", "hospital"),
        *profile.ids("long", "year"),
        *profile.newest_first("undated", "undated-energy"),
    ]
    assert body["next_cursor"] is None
    items = {item["statement_id"]: item for item in body["items"]}
    pensions = items[str(profile.statements["pensions"])]
    assert pensions == {
        "statement_id": str(profile.statements["pensions"]),
        "spoken_date": "2026-03-10",
        "excerpt": {
            "text": "Je demande que les petites pensions suivent enfin la hausse des prix.",
            "cut_before": False,
            "cut_after": False,
        },
        "verification_level": "official",
        "layer": "curated",
        "contributor": "bot:exemple",
        "contributor_profile": False,
        "source": {
            "kind": "parliament_record",
            "url": "https://assemblee.example/seances/1",
            "title": "Séance fictive du 10 mars 2026",
            "publisher": "Assemblée fictive",
        },
        "moment": None,
        "topics": [{"slug": "retraites", "label": "Retraites"}],
    }
    long = items[str(profile.statements["long"])]
    # The start of the statement, cut between two words; every theme of its passages, by label.
    assert TWO_PASSAGES.startswith(long["excerpt"]["text"])
    assert 200 < len(long["excerpt"]["text"]) <= 280
    assert (long["excerpt"]["cut_before"], long["excerpt"]["cut_after"]) == (False, True)
    assert [topic["slug"] for topic in long["topics"]] == ["ecole", "retraites"]
    assert long["source"] == {
        "kind": "speech_text",
        "url": "https://discours.example/2025/ecoles",
        "title": None,
        "publisher": None,
    }
    # A date known to the year shows the year; no date, none.
    assert items[str(profile.statements["year"])]["spoken_date"] == "2024"
    assert [t["slug"] for t in items[str(profile.statements["year"])]["topics"]] == [
        "banques",
        "sante",
    ]
    undated = items[str(profile.statements["undated"])]
    assert (undated["spoken_date"], undated["topics"]) == (None, [])


# S22 (CLAUDE.md principle 1): an excerpt of a recording is listed with its moment; a text's
# with none.
async def test_the_timeline_gives_the_moment_of_a_video(
    client: httpx.AsyncClient,
    profile: Profile,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await as_recording(session_factory, profile.statements["long"], moment=(65_000, 90_000))

    body = await timeline(client, profile.camille)

    items = {item["statement_id"]: item for item in body["items"]}
    long = items[str(profile.statements["long"])]
    assert long["source"]["kind"] == "video"
    assert long["moment"] == {"start_ms": 65_000, "end_ms": 90_000}
    assert items[str(profile.statements["pensions"])]["moment"] is None


# S14-T43
async def test_timeline_pages_with_a_cursor_without_gap_or_repeat(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    whole = listed(await timeline(client, profile.camille))
    pages: list[list[str]] = []
    cursor: str | None = None
    for _ in range(10):
        params = {"limit": 1} if cursor is None else {"limit": 1, "cursor": cursor}
        body = await timeline(client, profile.camille, **params)
        pages.append(listed(body))
        cursor = body["next_cursor"]
        if cursor is None:
            break
    by_two = await timeline(client, profile.camille, limit=2)
    rest = await timeline(client, profile.camille, limit=50, cursor=by_two["next_cursor"])

    # One statement a page: the two of the same day, the dated ones, then the undated ones.
    assert len(whole) == 6
    assert [page for page in pages if len(page) != 1] == []
    assert [page[0] for page in pages] == whole
    assert listed(by_two) + listed(rest) == whole
    assert rest["next_cursor"] is None
    # A cursor says nothing readable of the statement it points to.
    assert str(profile.statements["pensions"]) not in str(by_two["next_cursor"])


# S14-T44
async def test_timeline_filters_by_topic_period_and_source_kind(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    camille = profile.camille
    pensions = await timeline(client, camille, topic="retraites")
    period = await timeline(client, camille, **{"from": "2025-01-01", "to": "2026-03-10"})
    since = await timeline(client, camille, **{"from": "2026-03-10"})
    until = await timeline(client, camille, to="2025-11-01")
    speeches = await timeline(client, camille, source_kind="speech_text")
    both = await timeline(client, camille, topic="retraites", **{"from": "2026-01-01"})
    paged = await timeline(client, camille, topic="retraites", limit=1)
    nothing = await timeline(client, camille, topic="langues-regionales")

    assert listed(pensions) == profile.ids("pensions", "long")
    # With a theme, the excerpt is the first passage that carries it, not the start.
    excerpt = pensions["items"][1]["excerpt"]
    assert excerpt["text"].startswith(PENSIONS.format(n=1)[:40])
    assert excerpt["text"] in TWO_PASSAGES
    assert (excerpt["cut_before"], excerpt["cut_after"]) == (True, True)
    # Both days of a period count; a statement without a date is left out of any period.
    assert listed(period) == [*profile.newest_first("pensions", "hospital"), *profile.ids("long")]
    assert listed(since) == profile.newest_first("pensions", "hospital")
    assert listed(until) == profile.ids("year")
    assert listed(speeches) == profile.ids("long")
    assert listed(both) == profile.ids("pensions")
    # Filters hold from one page to the next.
    assert listed(paged) == profile.ids("pensions")
    following = await timeline(
        client, camille, topic="retraites", limit=1, cursor=paged["next_cursor"]
    )
    assert listed(following) == profile.ids("long")
    assert following["next_cursor"] is None
    assert (nothing["items"], nothing["next_cursor"]) == ([], None)


# S14-T45
async def test_timeline_shows_only_what_a_default_list_shows(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    camille = listed(await timeline(client, profile.camille))
    david = listed(await timeline(client, profile.david))
    silent = await timeline(client, profile.silent)

    assert not {*profile.ids("hidden", "unverifiable", "david")} & set(camille)
    assert david == profile.ids("david")
    assert silent == {"items": [], "next_cursor": None}
    # Nor through a filter that their labels match.
    assert listed(await timeline(client, profile.camille, topic="retraites")) == profile.ids(
        "pensions", "long"
    )


# S14-T46
@pytest.mark.parametrize(
    "params",
    [
        {"cursor": "not-a-cursor"},
        {"cursor": "e30"},
        {"from": "2026-13-01"},
        {"from": "10/03/2026"},
        {"to": "2026"},
        {"from": "2026-03-11", "to": "2026-03-10"},
        {"topic": "inconnu"},
        {"topic": "Retraites !"},
        {"source_kind": "rumeur"},
        {"limit": "0"},
        {"limit": "51"},
    ],
    ids="-".join,
)
async def test_a_malformed_cursor_period_or_unknown_topic_is_422(
    client: httpx.AsyncClient, profile: Profile, params: dict[str, str]
) -> None:
    response = await client.get(f"/v1/persons/{profile.camille.id}/timeline", params=params)

    assert response.status_code == 422, response.text
    assert response.headers["content-type"] == "application/problem+json"
    # The answer never echoes what was sent.
    for value in params.values():
        assert len(value) <= 4 or value not in response.text


# S14-T47
async def test_a_person_card_tells_its_coverage(
    client: httpx.AsyncClient, profile: Profile
) -> None:
    camille = (await client.get(f"/v1/persons/{profile.camille.id}")).json()
    silent = (await client.get(f"/v1/persons/{profile.silent.id}")).json()

    # Six statements a default list shows, seven passages (the long one has two); the oldest
    # date is known to the year only.
    assert camille["coverage"] == {
        "statements": 6,
        "passages": 7,
        "first_date": "2024",
        "last_date": "2026-03-10",
    }
    assert camille["display_name"] == "Camille Exemple"
    assert silent["coverage"] == {
        "statements": 0,
        "passages": 0,
        "first_date": None,
        "last_date": None,
    }


# S14-T48
async def test_timeline_query_uses_the_person_index(
    profile: Profile, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    cursor = TimelineCursor(day(2026, 3, 10), profile.statements["pensions"])
    queries: dict[str, Select[Any]] = {
        "first page": timeline_query(profile.camille.id, TimelineFilters(), after=None, limit=21),
        "next page": timeline_query(profile.camille.id, TimelineFilters(), after=cursor, limit=21),
        # The two ends of the coverage are the two ends of the same index.
        "oldest date": spoken_bound_query(profile.camille.id, last=False),
        "newest date": spoken_bound_query(profile.camille.id, last=True),
    }
    plans: dict[str, str] = {}
    async with session_factory() as session:
        # A handful of rows: without this the planner reads the whole table, rightly.
        await session.execute(text("SET enable_seqscan = off"))
        connection = await session.connection()
        for name, query in queries.items():
            compiled = query.compile(
                dialect=connection.dialect, compile_kwargs={"literal_binds": True}
            )
            rows = await connection.exec_driver_sql("EXPLAIN " + str(compiled))
            plans[name] = "\n".join(row[0] for row in rows)

    for name, plan in plans.items():
        # The index gives the person's statements already in the order of the timeline.
        assert "ix_statement_person_id_spoken_at" in plan, name
        assert "Seq Scan on statement" not in plan, name
        assert "Sort" not in plan, name
