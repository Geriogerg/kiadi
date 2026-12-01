# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wikidata adapter: parser on a recorded-shape fixture, HTTP behaviour on a fake transport."""

import json
import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from tenacity import wait_none

from paroles.adapters.sources.wikidata import (
    ENDPOINT,
    WikidataPersonDirectory,
    build_query,
    parse_response,
)
from paroles.domain.errors import DirectoryError
from paroles.ports.person_directory import (
    ROLE_PARTY_MEMBER,
    ROLE_POSITION,
    DirectoryAffiliation,
    DirectoryPerson,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "wikidata" / "sparql_persons.json"
USER_AGENT = "paroles-tests/0 (+https://exemple.example/contact)"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
A, B = "Q1000001", "Q1000002"


def _fixture_text() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def _files(folder: Path) -> list[Path]:
    return sorted(folder.iterdir())


# --- Query --------------------------------------------------------------------------------------


def test_query_lists_the_batch_and_the_properties() -> None:
    query = build_query(["Q1", "Q22"])

    assert "VALUES ?person { wd:Q1 wd:Q22 }" in query
    for expected in ("wdt:P27/wdt:P297", "wdt:P4123", "p:P102", "p:P39", "pq:P580", "pq:P582"):
        assert expected in query
    assert 'FILTER(LANG(?value) IN ("fr", "mul", "en"))' in query
    assert "wikibase:DeprecatedRank" in query


@pytest.mark.parametrize("qid", ["Q0", "q1", "Q1 } UNION { ?s ?p ?o", "wd:Q1", ""])
def test_query_refuses_what_is_not_a_qid(qid: str) -> None:
    with pytest.raises(ValueError, match="not a Wikidata QID"):
        build_query(["Q1", qid])


# --- Parser -------------------------------------------------------------------------------------


def test_parser_reads_the_fixture() -> None:
    persons = parse_response(json.loads(_fixture_text()))

    assert set(persons) == {A, B}
    assert persons[A] == DirectoryPerson(
        qid=A,
        labels={"en": "Example Person", "fr": "Personne Exemple", "mul": "Personne Exemple"},
        aliases=("Exemple", "P. Exemple"),
        country_codes=("BE", "FR"),
        affiliations=(
            DirectoryAffiliation(
                "Q2000001", "Parti Exemple", ROLE_PARTY_MEMBER, date(2010, 1, 1), date(2015, 6, 30)
            ),
            DirectoryAffiliation("Q2000002", "Second Party", ROLE_PARTY_MEMBER),
            DirectoryAffiliation(
                "Q2000003", "Mouvement Exemple", ROLE_PARTY_MEMBER, date(2016, 1, 1)
            ),
            DirectoryAffiliation("Q2000004", "Q2000004", ROLE_PARTY_MEMBER),
            DirectoryAffiliation(
                "Q3000001",
                "membre de l'Assemblée Exemple",
                ROLE_POSITION,
                date(2017, 6, 21),
                date(2022, 6, 21),
            ),
            DirectoryAffiliation(
                "Q3000002", "maire d'Exempleville", ROLE_POSITION, date(2008, 3, 16)
            ),
        ),
        an_actor_refs=("PA12345",),
    )


def test_parser_keeps_a_person_named_only_under_the_multilingual_code() -> None:
    person = parse_response(json.loads(_fixture_text()))[B]

    assert person.labels == {"mul": "Autre Exemple"}
    assert person.affiliations == ()
    assert person.country_codes == ()


def test_parser_reports_every_assembly_reference_so_the_caller_sees_the_ambiguity() -> None:
    person = parse_response(json.loads(_fixture_text()))[B]

    assert person.an_actor_refs == ("PA111", "PA222")


def test_parser_returns_nothing_for_an_empty_result() -> None:
    assert parse_response({"head": {"vars": []}, "results": {"bindings": []}}) == {}


@pytest.mark.parametrize(
    "payload",
    [None, [], "text", {}, {"results": {}}, {"results": {"bindings": {}}}, {"results": None}],
)
def test_parser_refuses_what_is_not_a_sparql_result(payload: object) -> None:
    with pytest.raises(DirectoryError, match="unexpected response"):
        parse_response(payload)


def test_parser_ignores_dates_it_cannot_read() -> None:
    row = json.loads(_fixture_text())["results"]["bindings"][10]
    row["start"]["value"] = "-0044-03-15T00:00:00Z"
    row["end"]["value"] = "not a date"

    (affiliation,) = parse_response({"results": {"bindings": [row]}})[A].affiliations

    assert (affiliation.start_date, affiliation.end_date) == (None, None)


# --- HTTP ---------------------------------------------------------------------------------------


class Server:
    """A fake endpoint that answers with the queued responses, then with the fixture."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.requests: list[httpx.Request] = []
        self._queue = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self._queue.pop(0) if self._queue else httpx.Response(200, text=_fixture_text())
        if isinstance(answer, Exception):
            raise answer
        return answer


def _directory(
    server: Server,
    *,
    cache_dir: Path | None = None,
    cache_ttl: timedelta = timedelta(hours=24),
    batch_size: int = 50,
    now: Callable[[], datetime] = lambda: NOW,
) -> WikidataPersonDirectory:
    return WikidataPersonDirectory(
        httpx.AsyncClient(transport=httpx.MockTransport(server)),
        user_agent=USER_AGENT,
        cache_dir=cache_dir,
        cache_ttl=cache_ttl,
        batch_size=batch_size,
        max_attempts=3,
        wait=wait_none(),
        now=now,
    )


async def test_fetch_posts_the_query_and_returns_the_persons() -> None:
    server = Server()

    persons = await _directory(server).fetch([B, A, A])

    assert set(persons) == {A, B}
    (request,) = server.requests
    assert request.method == "POST"
    assert str(request.url) == ENDPOINT
    assert request.headers["User-Agent"] == USER_AGENT
    assert request.headers["Accept"] == "application/sparql-results+json"
    assert parse_qs(request.content.decode())["query"] == [build_query([A, B])]


async def test_fetch_sends_one_query_per_batch() -> None:
    server = Server()

    await _directory(server, batch_size=1).fetch([A, B])

    queries = [parse_qs(request.content.decode())["query"][0] for request in server.requests]
    assert queries == [build_query([A]), build_query([B])]


async def test_fetch_without_qids_asks_nothing() -> None:
    server = Server()

    assert await _directory(server).fetch([]) == {}
    assert server.requests == []


async def test_raw_response_is_cached_and_reused(tmp_path: Path) -> None:
    server = Server()
    directory = _directory(server, cache_dir=tmp_path / "wikidata")

    first = await directory.fetch([A, B])
    second = await directory.fetch([A, B])

    assert first == second
    assert len(server.requests) == 1
    (cached,) = _files(tmp_path / "wikidata")
    assert cached.suffix == ".json"
    assert cached.read_text(encoding="utf-8") == _fixture_text()


async def test_an_expired_cache_entry_is_fetched_again(tmp_path: Path) -> None:
    server = Server()
    await _directory(server, cache_dir=tmp_path).fetch([A])
    (cached,) = _files(tmp_path)
    two_days_ago = (NOW - timedelta(days=2)).timestamp()
    os.utime(cached, (two_days_ago, two_days_ago))

    await _directory(server, cache_dir=tmp_path).fetch([A])

    assert len(server.requests) == 2


async def test_a_zero_lifetime_always_asks_wikidata_and_still_writes_the_cache(
    tmp_path: Path,
) -> None:
    server = Server()
    directory = _directory(server, cache_dir=tmp_path, cache_ttl=timedelta(0))

    await directory.fetch([A])
    await directory.fetch([A])

    assert len(server.requests) == 2
    assert len(_files(tmp_path)) == 1


async def test_a_damaged_cache_entry_is_fetched_again(tmp_path: Path) -> None:
    server = Server()
    await _directory(server, cache_dir=tmp_path).fetch([A])
    (cached,) = _files(tmp_path)
    cached.write_text("{ damaged", encoding="utf-8")

    persons = await _directory(server, cache_dir=tmp_path).fetch([A])

    assert A in persons
    assert len(server.requests) == 2


async def test_busy_or_failing_endpoint_is_retried() -> None:
    server = Server(
        httpx.Response(503), httpx.Response(429), httpx.Response(200, text=_fixture_text())
    )

    persons = await _directory(server).fetch([A])

    assert A in persons
    assert len(server.requests) == 3


async def test_a_network_error_is_retried() -> None:
    server = Server(httpx.ConnectError("no route"))

    assert A in await _directory(server).fetch([A])
    assert len(server.requests) == 2


async def test_fetch_gives_up_after_the_last_attempt(tmp_path: Path) -> None:
    server = Server(httpx.Response(503), httpx.Response(503), httpx.ReadTimeout("slow"))

    with pytest.raises(DirectoryError, match="after 3 attempts"):
        await _directory(server, cache_dir=tmp_path).fetch([A])

    assert len(server.requests) == 3
    assert _files(tmp_path) == []


async def test_a_refused_query_is_not_retried() -> None:
    server = Server(httpx.Response(400, text="MalformedQueryException"))

    with pytest.raises(DirectoryError, match="HTTP 400"):
        await _directory(server).fetch([A])

    assert len(server.requests) == 1


async def test_a_response_that_is_not_json_is_refused_and_not_cached(tmp_path: Path) -> None:
    server = Server(httpx.Response(200, text="<html>maintenance</html>"))

    with pytest.raises(DirectoryError, match="not JSON"):
        await _directory(server, cache_dir=tmp_path).fetch([A])

    assert _files(tmp_path) == []
