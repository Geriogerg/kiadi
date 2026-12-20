# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wikidata adapter: parser on a recorded response, HTTP behaviour on a fake transport."""

import json
import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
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
from paroles.domain.enums import DatePrecision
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
A, B, C = "Q5829", "Q12963", "Q3052772"  # the persons of the recorded response


def _fixture_text() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def _files(folder: Path) -> list[Path]:
    return sorted(folder.iterdir())


# --- Query --------------------------------------------------------------------------------------


def test_query_lists_the_batch_and_the_properties() -> None:
    query = build_query(["Q1", "Q22"])

    assert "VALUES ?person { wd:Q1 wd:Q22 }" in query
    for expected in ("wdt:P27/wdt:P297", "wdt:P4123", "p:P102", "p:P39", "pqv:P580", "pqv:P582"):
        assert expected in query
    assert 'FILTER(LANG(?value) IN ("fr", "mul", "en"))' in query
    assert "wikibase:DeprecatedRank" in query
    assert query.count("wikibase:timePrecision") == 4  # start and end, parties and positions


@pytest.mark.parametrize("qid", ["Q0", "q1", "Q1 } UNION { ?s ?p ?o", "wd:Q1", ""])
def test_query_refuses_what_is_not_a_qid(qid: str) -> None:
    with pytest.raises(ValueError, match="not a Wikidata QID"):
        build_query(["Q1", qid])


# --- Parser -------------------------------------------------------------------------------------
# The fixture is a real response (see tests/fixtures/wikidata/README.md). Cases it does not hold
# are built by hand below, with made-up identifiers.


def _recorded() -> dict[str, DirectoryPerson]:
    return parse_response(json.loads(_fixture_text()))


def _affiliation(person: DirectoryPerson, org_qid: str, start: date | None) -> DirectoryAffiliation:
    (found,) = [
        item
        for item in person.affiliations
        if item.org_wikidata_qid == org_qid and item.start_date == start
    ]
    return found


def test_parser_reads_the_recorded_response() -> None:
    persons = _recorded()

    assert set(persons) == {A, B, C}
    assert persons[B].labels == {
        "en": "François Bayrou",
        "fr": "François Bayrou",
        "mul": "François Bayrou",
    }
    assert persons[B].country_codes == ("FR",)
    assert "Francois Bayrou" in persons[B].aliases
    assert [len(persons[qid].affiliations) for qid in (A, B, C)] == [13, 21, 8]
    assert {item.role for item in persons[B].affiliations} == {ROLE_PARTY_MEMBER, ROLE_POSITION}


def test_parser_keeps_a_person_named_only_under_the_multilingual_code() -> None:
    assert _recorded()[A].labels == {"mul": "Jean-Luc Mélenchon"}


def test_parser_reads_the_assembly_references() -> None:
    persons = _recorded()

    assert persons[A].an_actor_refs == ("PA2150",)
    # Two identifiers for one person: both are reported, so the caller sees the ambiguity.
    assert persons[B].an_actor_refs == ("PA125869", "PA410")
    assert persons[C].an_actor_refs == ()


def test_parser_reads_each_date_with_its_precision() -> None:
    persons = _recorded()

    # Known to the year: Wikidata returns 1 January, the precision says it is not a real day.
    party = _affiliation(persons[C], "Q170972", date(2006, 1, 1))
    assert (party.start_precision, party.end_date, party.end_precision) == (
        DatePrecision.YEAR,
        date(2009, 1, 1),
        DatePrecision.YEAR,
    )
    # Known to the month.
    movement = _affiliation(persons[C], "Q23731823", date(2016, 4, 1))
    assert (movement.start_precision, movement.end_date, movement.end_precision) == (
        DatePrecision.MONTH,
        None,
        None,
    )
    # Known to the day, with an end known to the year only.
    seat = _affiliation(persons[A], "Q14828018", date(1986, 9, 28))
    assert (seat.start_precision, seat.end_date, seat.end_precision) == (
        DatePrecision.DAY,
        date(1995, 1, 1),
        DatePrecision.YEAR,
    )


def test_parser_keeps_an_undated_statement() -> None:
    undated = _affiliation(_recorded()[B], "Q2037506", None)

    assert undated.org_label == "Centre démocrate"
    assert (undated.start_precision, undated.end_date, undated.end_precision) == (None, None, None)


def test_parser_never_returns_a_date_without_its_precision() -> None:
    for person in _recorded().values():
        for item in person.affiliations:
            assert (item.start_date is None) == (item.start_precision is None)
            assert (item.end_date is None) == (item.end_precision is None)


PERSON = "Q1000001"
ENTITY = "http://www.wikidata.org/entity/"
XSD = "http://www.w3.org/2001/XMLSchema#"


def _literal(value: str, **extra: str) -> dict[str, str]:
    return {"type": "literal", "value": value, **extra}


def _fact(kind: str, value: str, **extra: str) -> dict[str, Any]:
    return {
        "person": {"type": "uri", "value": f"{ENTITY}{PERSON}"},
        "kind": _literal(kind),
        "value": _literal(value, **extra),
    }


def _statement(
    kind: str = "party",
    *,
    statement: str = "s1",
    org: dict[str, str] | None = None,
    labels: dict[str, str] | None = None,
    start: tuple[str, int] | None = None,
    end: tuple[str, int] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "person": {"type": "uri", "value": f"{ENTITY}{PERSON}"},
        "kind": _literal(kind),
        "statement": {"type": "uri", "value": f"{ENTITY}statement/{statement}"},
        "org": org or {"type": "uri", "value": f"{ENTITY}Q2000001"},
    }
    for language, label in (labels or {}).items():
        row[f"orgLabel{language.capitalize()}"] = _literal(label, **{"xml:lang": language})
    for name, moment in (("start", start), ("end", end)):
        if moment:
            row[name] = _literal(moment[0], datatype=f"{XSD}dateTime")
            row[f"{name}Precision"] = _literal(str(moment[1]), datatype=f"{XSD}integer")
    return row


def _parse(*rows: dict[str, Any]) -> DirectoryPerson:
    return parse_response({"results": {"bindings": list(rows)}})[PERSON]


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (14, DatePrecision.DAY),
        (11, DatePrecision.DAY),
        (10, DatePrecision.MONTH),
        (9, DatePrecision.YEAR),
    ],
)
def test_parser_maps_the_wikidata_precision_levels(level: int, expected: DatePrecision) -> None:
    (item,) = _parse(_statement(start=("2016-01-01T00:00:00Z", level))).affiliations

    assert (item.start_date, item.start_precision) == (date(2016, 1, 1), expected)


@pytest.mark.parametrize("level", [8, 7, 0])
def test_parser_leaves_out_a_date_coarser_than_the_year(level: int) -> None:
    """A decade or a century is not a date: storing its first day would invent one."""
    (item,) = _parse(_statement(start=("1980-01-01T00:00:00Z", level))).affiliations

    assert (item.start_date, item.start_precision) == (None, None)


def test_parser_leaves_out_a_date_it_cannot_read_or_without_precision() -> None:
    unreadable = _statement(start=("-0044-03-15T00:00:00Z", 11), end=("not a date", 11))
    without_precision = _statement(
        statement="s2",
        org={"type": "uri", "value": f"{ENTITY}Q2000002"},
        start=("2016-01-01T00:00:00Z", 11),
    )
    del without_precision["startPrecision"]

    first, second = _parse(unreadable, without_precision).affiliations

    for item in (first, second):
        assert (item.start_date, item.start_precision) == (None, None)
        assert (item.end_date, item.end_precision) == (None, None)


def test_parser_merges_the_rows_of_one_statement() -> None:
    """A repeated qualifier gives several rows: earliest start, latest end, one affiliation."""
    rows = [
        _statement(start=("2012-01-01T00:00:00Z", 9), end=("2015-06-30T00:00:00Z", 11)),
        _statement(start=("2010-03-01T00:00:00Z", 10), end=("2014-01-01T00:00:00Z", 9)),
    ]

    (item,) = _parse(*rows).affiliations

    assert (item.start_date, item.start_precision) == (date(2010, 3, 1), DatePrecision.MONTH)
    assert (item.end_date, item.end_precision) == (date(2015, 6, 30), DatePrecision.DAY)


def test_parser_prefers_the_french_name_of_an_organisation_then_falls_back() -> None:
    rows = [
        _statement(statement="s1", labels={"fr": "Parti Exemple", "en": "Example Party"}),
        _statement(
            statement="s2",
            org={"type": "uri", "value": f"{ENTITY}Q2000002"},
            labels={"en": "Second Party"},
        ),
        _statement(statement="s3", org={"type": "uri", "value": f"{ENTITY}Q2000003"}),
    ]

    labels = [item.org_label for item in _parse(*rows).affiliations]

    assert labels == ["Parti Exemple", "Second Party", "Q2000003"]


def test_parser_ignores_unknown_values_and_invalid_codes() -> None:
    person = _parse(
        _fact("label", "Personne Exemple", **{"xml:lang": "fr"}),
        _fact("citizenship", "FR"),
        _fact("citizenship", "fra"),
        _fact("an_member_id", "12345"),
        _fact("an_member_id", "PA12345"),
        # "Unknown value" in Wikidata comes back as a blank node, not as an entity.
        _statement(org={"type": "bnode", "value": "b0"}),
    )

    assert person.country_codes == ("FR",)
    assert person.an_actor_refs == ("PA12345",)
    assert person.affiliations == ()


def test_x_accounts_are_read_from_p2002_without_ended_ones() -> None:
    # ADR-0034 point 15: the statements of the best rank (preferred if any, else normal; never
    # deprecated) and without an end time are chosen by the query; the parser keeps the handles
    # that X could have, once each whatever their case. Invented handles.
    query = build_query(["Q1"])
    person = _parse(
        _fact("x_account", "Compte_Fictif"),
        _fact("x_account", "compte_fictif"),  # the same account
        _fact("x_account", "autre_compte_1"),
        _fact("x_account", "@avec_arobase"),
        _fact("x_account", "un compte"),
        _fact("x_account", "beaucoup_trop_long"),  # 18 characters: X allows 15
    )

    assert "?accountStatement ps:P2002 ?value" in query
    assert "?accountStatement a wikibase:BestRank" in query
    assert "FILTER NOT EXISTS { ?accountStatement pq:P582 ?accountEnd }" in query
    assert person.x_accounts == ("autre_compte_1", "Compte_Fictif")
    assert _parse(_fact("label", "Personne Exemple", **{"xml:lang": "fr"})).x_accounts == ()


def test_an_item_says_whether_it_is_a_human() -> None:
    # S25 (ADR-0036): a person a moderator accepts is a human being, P31 "instance of" Q5
    # "human" (https://www.wikidata.org/wiki/Q5), never a place, a party or a work that has a
    # label too; a fictional character is an instance of another item. A made-up item.
    query = build_query(["Q1"])
    label = _fact("label", "Personne Exemple", **{"xml:lang": "fr"})
    human = {"person": {"type": "uri", "value": f"{ENTITY}{PERSON}"}, "kind": _literal("human")}

    assert "?person wdt:P31 wd:Q5 ." in query
    assert _parse(label, human).is_human
    assert not _parse(label).is_human


def test_parser_returns_nothing_for_an_empty_result() -> None:
    assert parse_response({"head": {"vars": []}, "results": {"bindings": []}}) == {}


@pytest.mark.parametrize(
    "payload",
    [None, [], "text", {}, {"results": {}}, {"results": {"bindings": {}}}, {"results": None}],
)
def test_parser_refuses_what_is_not_a_sparql_result(payload: object) -> None:
    with pytest.raises(DirectoryError, match="unexpected response"):
        parse_response(payload)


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

    assert set(persons) == {A, B, C}
    (request,) = server.requests
    assert request.method == "POST"
    assert str(request.url) == ENDPOINT
    assert request.headers["User-Agent"] == USER_AGENT
    assert request.headers["Accept"] == "application/sparql-results+json"
    assert parse_qs(request.content.decode())["query"] == [build_query(sorted([A, B]))]


async def test_fetch_sends_one_query_per_batch() -> None:
    server = Server()

    await _directory(server, batch_size=1).fetch([A, B])

    queries = [parse_qs(request.content.decode())["query"][0] for request in server.requests]
    assert queries == [build_query([qid]) for qid in sorted([A, B])]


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
