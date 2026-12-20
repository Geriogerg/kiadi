# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wikidata as a directory of public figures, read through its SPARQL endpoint.

One query per batch of QIDs. Each result row carries one fact, tagged by ``?kind``, so the
facts of a person do not multiply each other.

Properties used (checked on wikidata.org, 2026-12-01):

- P27 "country of citizenship", then P297 "ISO 3166-1 alpha-2 code" of that country;
- P102 "member of political party" and P39 "position held", with the qualifiers P580
  "start time" and P582 "end time";
- P4123 "French National Assembly ID": "identifier for a member of the French National
  Assembly on the official website (do not confuse with Sycomore ID)". Its values are digits
  (format constraint ``[1-9]\\d*``) and its formatter URL is
  ``https://www.assemblee-nationale.fr/dyn/deputes/PA$1``: the Assembly's own reference is
  "PA" followed by the value. Source: https://www.wikidata.org/wiki/Property:P4123
- P31 "instance of" Q5 "human" (https://www.wikidata.org/wiki/Q5), directly: a person a
  moderator accepts is a human being (S25, ADR-0036), never a place, a party, a work or a
  fictional character (an instance of another item);
- P2002 "X username" (formerly "Twitter username"; https://www.wikidata.org/wiki/Property:P2002):
  only its statements of the best rank (``wikibase:BestRank``: preferred ones if there are
  any, else normal ones, never deprecated ones) and without the qualifier P582 "end time" (an
  account no longer used). Never used to attribute anything: the maintainer checks an account
  before it counts (``x_accounts`` in persons.yaml, ADR-0034 point 15).

Names are read in French, in English and under Wikidata's language code "mul" ("multiple
languages"): when a name is the same in every language, Wikidata may keep it only there.

Dates are read with their precision (``wikibase:timePrecision`` of the full value: 11 day,
10 month, 9 year). A date known only to the year or the month comes back as the first day of
that period, so the precision is what tells a real 1 January from "some time that year". A date
coarser than the year (decade, century) cannot be stored as a date and is left out.
Source: https://www.mediawiki.org/wiki/Wikibase/Indexing/RDF_Dump_Format#Time
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from paroles.domain.enums import DatePrecision
from paroles.domain.errors import DirectoryError
from paroles.domain.x_addresses import X_HANDLE
from paroles.ports.person_directory import (
    ROLE_PARTY_MEMBER,
    ROLE_POSITION,
    DirectoryAffiliation,
    DirectoryPerson,
)

ENDPOINT = "https://query.wikidata.org/sparql"
# Order of preference for the name of a party or a position.
LANGUAGES = ("fr", "mul", "en")
AN_MEMBER_ID_PREFIX = "PA"

_QID = re.compile(r"^Q[1-9][0-9]*$")
_ENTITY_PREFIX = "http://www.wikidata.org/entity/"
_ISO_COUNTRY = re.compile(r"^[A-Z]{2}$")
_AN_MEMBER_ID = re.compile(r"^[1-9][0-9]*$")
_XSD_DATETIME = "http://www.w3.org/2001/XMLSchema#dateTime"
# wikibase:timePrecision: 9 year, 10 month, 11 day (12 to 14: hour to second).
_PRECISION_YEAR = 9
_PRECISION_MONTH = 10
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR = 500

_AFFILIATION = """\
  UNION {{
    ?person p:{prop} ?statement .
    ?statement ps:{prop} ?org ; wikibase:rank ?rank .
    FILTER(?rank != wikibase:DeprecatedRank)
    OPTIONAL {{
      ?statement pqv:P580 ?startNode .
      ?startNode wikibase:timeValue ?start ; wikibase:timePrecision ?startPrecision .
    }}
    OPTIONAL {{
      ?statement pqv:P582 ?endNode .
      ?endNode wikibase:timeValue ?end ; wikibase:timePrecision ?endPrecision .
    }}
    OPTIONAL {{ ?org rdfs:label ?orgLabelFr . FILTER(LANG(?orgLabelFr) = "fr") }}
    OPTIONAL {{ ?org rdfs:label ?orgLabelMul . FILTER(LANG(?orgLabelMul) = "mul") }}
    OPTIONAL {{ ?org rdfs:label ?orgLabelEn . FILTER(LANG(?orgLabelEn) = "en") }}
    BIND("{kind}" AS ?kind)
  }}
"""

_QUERY = """\
SELECT ?person ?kind ?value ?statement ?org ?orgLabelFr ?orgLabelMul ?orgLabelEn
       ?start ?startPrecision ?end ?endPrecision
WHERE {{
  VALUES ?person {{ {values} }}
  {{
    ?person rdfs:label ?value .
    FILTER(LANG(?value) IN ({languages}))
    BIND("label" AS ?kind)
  }}
  UNION {{
    ?person skos:altLabel ?value .
    FILTER(LANG(?value) IN ({languages}))
    BIND("alias" AS ?kind)
  }}
  UNION {{
    ?person wdt:P27/wdt:P297 ?value .
    BIND("citizenship" AS ?kind)
  }}
  UNION {{
    ?person wdt:P4123 ?value .
    BIND("an_member_id" AS ?kind)
  }}
  UNION {{
    ?person wdt:P31 wd:Q5 .
    BIND("human" AS ?kind)
  }}
  UNION {{
    ?person p:P2002 ?accountStatement .
    ?accountStatement ps:P2002 ?value .
    ?accountStatement a wikibase:BestRank .
    FILTER NOT EXISTS {{ ?accountStatement pq:P582 ?accountEnd }}
    BIND("x_account" AS ?kind)
  }}
{party}{position}}}
"""


def build_query(qids: Sequence[str]) -> str:
    """Return the SPARQL query for one batch of QIDs."""
    for qid in qids:
        if not _QID.fullmatch(qid):
            raise ValueError(f"not a Wikidata QID: {qid!r}")
    return _QUERY.format(
        values=" ".join(f"wd:{qid}" for qid in qids),
        languages=", ".join(f'"{language}"' for language in LANGUAGES),
        party=_AFFILIATION.format(prop="P102", kind="party"),
        position=_AFFILIATION.format(prop="P39", kind="position"),
    )


def _qid(binding: Mapping[str, Any] | None) -> str | None:
    """The QID of an entity IRI; None for anything else (unknown value, literal)."""
    if binding is None or binding.get("type") != "uri":
        return None
    value = str(binding.get("value", ""))
    qid = value.removeprefix(_ENTITY_PREFIX)
    return qid if value.startswith(_ENTITY_PREFIX) and _QID.fullmatch(qid) else None


def _text(binding: Mapping[str, Any] | None) -> str | None:
    if binding is None or binding.get("type") != "literal":
        return None
    return str(binding.get("value", "")).strip() or None


def _date(binding: Mapping[str, Any] | None) -> date | None:
    """The day of a date literal; None for an unknown value or a date before year 1."""
    if binding is None or binding.get("datatype") != _XSD_DATETIME:
        return None
    try:
        return date.fromisoformat(str(binding.get("value", ""))[:10])
    except ValueError:
        return None


def _precision(binding: Mapping[str, Any] | None) -> DatePrecision | None:
    """The precision of a date; None when it is missing or coarser than the year."""
    if binding is None:
        return None
    try:
        level = int(str(binding.get("value", "")))
    except ValueError:
        return None
    if level < _PRECISION_YEAR:
        return None
    if level == _PRECISION_YEAR:
        return DatePrecision.YEAR
    return DatePrecision.MONTH if level == _PRECISION_MONTH else DatePrecision.DAY


_Moment = tuple[date, DatePrecision]


def _moment(row: Mapping[str, Any], variable: str) -> _Moment | None:
    """A date with its precision; None unless both can be read."""
    day = _date(row.get(variable))
    precision = _precision(row.get(f"{variable}Precision"))
    return (day, precision) if day and precision else None


class _Statement:
    """Rows of one Wikidata statement: a repeated qualifier gives several rows."""

    def __init__(self, org_qid: str) -> None:
        self.org_qid = org_qid
        self.labels: dict[str, str] = {}
        self.starts: set[_Moment] = set()
        self.ends: set[_Moment] = set()

    def add(self, row: Mapping[str, Any]) -> None:
        for language in LANGUAGES:
            label = _text(row.get(f"orgLabel{language.capitalize()}"))
            if label:
                self.labels[language] = label
        for moments, variable in ((self.starts, "start"), (self.ends, "end")):
            moment = _moment(row, variable)
            if moment:
                moments.add(moment)

    def affiliation(self, role: str) -> DirectoryAffiliation:
        # Several start (or end) dates on one statement: keep the earliest start, the latest end.
        start = min(self.starts, default=None)
        end = max(self.ends, default=None)
        return DirectoryAffiliation(
            org_wikidata_qid=self.org_qid,
            org_label=next(
                (self.labels[language] for language in LANGUAGES if language in self.labels),
                self.org_qid,
            ),
            role=role,
            start_date=start[0] if start else None,
            end_date=end[0] if end else None,
            start_precision=start[1] if start else None,
            end_precision=end[1] if end else None,
        )


class _Facts:
    def __init__(self) -> None:
        self.labels: dict[str, str] = {}
        self.aliases: set[str] = set()
        self.country_codes: set[str] = set()
        self.an_member_ids: set[str] = set()
        self.x_accounts: dict[str, set[str]] = {}  # casefolded -> as written
        self.statements: dict[tuple[str, str], _Statement] = {}
        self.is_human = False

    def add(self, kind: str | None, row: Mapping[str, Any]) -> None:
        value = _text(row.get("value"))
        if kind == "human":
            self.is_human = True
        elif kind == "label" and value:
            self.labels[str(row["value"].get("xml:lang", ""))] = value
        elif kind == "alias" and value:
            self.aliases.add(value)
        elif kind == "citizenship" and value and _ISO_COUNTRY.fullmatch(value):
            self.country_codes.add(value)
        elif kind == "an_member_id" and value and _AN_MEMBER_ID.fullmatch(value):
            self.an_member_ids.add(value)
        elif kind == "x_account" and value and X_HANDLE.fullmatch(value):
            self.x_accounts.setdefault(value.casefold(), set()).add(value)
        elif kind in ("party", "position"):
            org_qid = _qid(row.get("org"))
            statement = row.get("statement", {}).get("value")
            if org_qid and statement:
                self.statements.setdefault((kind, str(statement)), _Statement(org_qid)).add(row)

    def person(self, qid: str) -> DirectoryPerson:
        roles = {"party": ROLE_PARTY_MEMBER, "position": ROLE_POSITION}
        affiliations = {
            statement.affiliation(roles[kind]) for (kind, _), statement in self.statements.items()
        }
        return DirectoryPerson(
            qid=qid,
            labels=dict(sorted(self.labels.items())),
            aliases=tuple(sorted(self.aliases)),
            country_codes=tuple(sorted(self.country_codes)),
            affiliations=tuple(
                sorted(
                    affiliations,
                    key=lambda item: (
                        item.role,
                        item.org_wikidata_qid,
                        item.start_date or date.min,
                        item.end_date or date.max,
                    ),
                )
            ),
            an_actor_refs=tuple(
                f"{AN_MEMBER_ID_PREFIX}{value}" for value in sorted(self.an_member_ids)
            ),
            # One account written in two cases is one account: the same form whatever the order
            # of the rows.
            x_accounts=tuple(min(self.x_accounts[key]) for key in sorted(self.x_accounts)),
            is_human=self.is_human,
        )


def parse_response(payload: object) -> dict[str, DirectoryPerson]:
    """Turn a SPARQL JSON result into persons keyed by QID.

    A QID without any row is left out: Wikidata has no such item (deleted, or merged into
    another one).

    Raises:
        DirectoryError: If the payload is not a SPARQL JSON result.
    """
    try:
        rows = payload["results"]["bindings"]  # type: ignore[index]  # checked by the except
    except (KeyError, TypeError) as exc:
        raise DirectoryError("Wikidata returned an unexpected response") from exc
    if not isinstance(rows, list):
        raise DirectoryError("Wikidata returned an unexpected response")
    facts: dict[str, _Facts] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        qid = _qid(row.get("person"))
        if qid is not None:
            facts.setdefault(qid, _Facts()).add(_text(row.get("kind")), row)
    return {qid: item.person(qid) for qid, item in facts.items()}


class _RetryableError(Exception):
    """The endpoint is busy or failing: worth another attempt."""


def _batches(qids: Sequence[str], size: int) -> Iterator[Sequence[str]]:
    for start in range(0, len(qids), size):
        yield qids[start : start + size]


class WikidataPersonDirectory:
    """Reads persons from the Wikidata Query Service, with a disk cache of raw responses."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        user_agent: str,
        endpoint: str = ENDPOINT,
        cache_dir: Path | None = None,
        cache_ttl: timedelta = timedelta(hours=24),
        batch_size: int = 50,
        max_attempts: int = 5,
        wait: wait_base | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._user_agent = user_agent
        self._endpoint = endpoint
        self._cache_dir = cache_dir
        self._cache_ttl = cache_ttl
        self._batch_size = batch_size
        self._max_attempts = max_attempts
        self._wait = wait or wait_exponential_jitter(initial=1, max=30)
        self._now = now

    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        found: dict[str, DirectoryPerson] = {}
        for batch in _batches(sorted(set(qids)), self._batch_size):
            found.update(parse_response(await self._query(build_query(batch))))
        return found

    def _cache_path(self, query: str) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / f"{hashlib.sha256(query.encode()).hexdigest()[:32]}.json"

    def _read_cache(self, path: Path | None) -> object | None:
        if path is None or self._cache_ttl <= timedelta(0):
            return None
        try:
            written = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            if self._now() - written > self._cache_ttl:
                return None
            cached: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # missing or damaged cache entry: ask Wikidata again
        return cached

    @staticmethod
    def _write_cache(path: Path | None, text: str) -> None:
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)

    async def _query(self, query: str) -> object:
        path = self._cache_path(query)
        cached = self._read_cache(path)
        if cached is not None:
            return cached
        text = await self._request(query)
        try:
            payload: object = json.loads(text)
        except ValueError as exc:
            raise DirectoryError("Wikidata returned a response that is not JSON") from exc
        self._write_cache(path, text)
        return payload

    async def _request(self, query: str) -> str:
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_attempts),
                wait=self._wait,
                retry=retry_if_exception_type((_RetryableError, httpx.TransportError)),
                reraise=True,
            ):
                with attempt:
                    return await self._post(query)
        except (_RetryableError, httpx.TransportError) as exc:
            raise DirectoryError(
                f"Wikidata could not be reached after {self._max_attempts} attempts"
            ) from exc
        raise DirectoryError("Wikidata was not queried")  # pragma: no cover (loop always returns)

    async def _post(self, query: str) -> str:
        response = await self._client.post(
            self._endpoint,
            data={"query": query},
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": self._user_agent,
            },
        )
        status = response.status_code
        if status == _HTTP_TOO_MANY_REQUESTS or status >= _HTTP_SERVER_ERROR:
            raise _RetryableError(f"HTTP {status}")
        if response.is_error:
            raise DirectoryError(f"Wikidata refused the query (HTTP {status})")
        return response.text
