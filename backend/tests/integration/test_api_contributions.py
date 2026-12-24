# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contributions (roadmap S20, ADR-0033): a signed-in account proposes the words of a person
with their source; the proposal waits, stored as an entry of the format, for the checks of
S21. Nothing is published here. Fictional persons and invented words only."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer
from tests.integration.test_verify_contributions import (
    KNOWN,
    MEDIA,
    TITLE,
    FakeFetcher,
    FakeTweets,
    article,
    received,
)

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.web.extraction import InProcessReader
from paroles.application.accounts import DeleteAccount
from paroles.application.add_moderator import add_moderator, seal_address
from paroles.application.contributions import Contributions, ContributionView
from paroles.application.entry_writer import EntryWriter
from paroles.application.seed import seed_bot_users
from paroles.application.verify_contributions import VerifyContributions
from paroles.domain.accounts import TERMS_VERSION, UserSession
from paroles.domain.contribution_entry import StatementProposal, proposal_entry
from paroles.domain.contributor_tier import TierRule
from paroles.domain.entities import AppUser, Person
from paroles.domain.entry_format import EntryV1, PartialDate
from paroles.domain.enums import (
    DataLayer,
    DatePrecision,
    PersonKind,
    PersonStatus,
    SourceKind,
    UserKind,
)
from paroles.domain.errors import RateLimitedError
from paroles.domain.ids import PersonId, SessionId, UserId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.recordings import MediaSpan
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchFailure, FetchOutcome
from paroles.ports.repositories import ChangeContext

from .conftest import (
    AUTH_SECRET,
    HANDLE,
    PII_KEY,
    Api,
    account_api,
    an_account,
    link_for,
    paused,
    signed_up,
    waiting_for_the_account,
)

pytestmark = pytest.mark.integration

PATH = "/v1/contributions"
QUOTE = "Ces mots sont inventés pour le test : il faut rouvrir la ligne de train du village."
URL = "https://www.journal-exemple.fr/politique/article-42"
PROBLEM_JSON = "application/problem+json"


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: RecordingMailer) -> Api:
    return account_api(migrated_url, app_url, mailer)


@dataclass(frozen=True, slots=True)
class Persons:
    active: Person
    proposed: Person
    rejected: Person


@pytest.fixture
async def persons(session_factory: async_sessionmaker[AsyncSession]) -> Persons:
    """A person of the site, one proposed and never reviewed, one refused: fictional."""
    registry = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.BOT,
        handle="bot:registre",
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    found = Persons(
        active=Person(
            id=PersonId(uuid7()),
            display_name="Personne Exemple",
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.CURATED,
            wikidata_qid="Q987654321",
        ),
        proposed=Person(
            id=PersonId(uuid7()),
            display_name="Personne Proposée",
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.COMMUNITY,
            status=PersonStatus.PROPOSED,
            created_by=registry.id,
        ),
        rejected=Person(
            id=PersonId(uuid7()),
            display_name="Personne Refusée",
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.COMMUNITY,
            wikidata_qid="Q987654322",
            status=PersonStatus.REJECTED,
            created_by=registry.id,
        ),
    )
    context = ChangeContext(author_id=registry.id, reason="test")
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(registry)
        for person in (found.active, found.proposed, found.rejected):
            await uow.persons.add(person, context)
        await uow.commit()
    return found


def proposal(person: Person, **changes: Any) -> dict[str, Any]:
    """The body of a proposed statement, as the site's form sends it."""
    return {
        "kind": "add_statement",
        "version": 1,
        "person_id": str(person.id),
        "text": QUOTE,
        "language": "fr",
        "spoken_at": "2026-11",
        "source": {"url": URL, "kind": "press_article"},
    } | changes


async def rows(
    session_factory: async_sessionmaker[AsyncSession], query: str, **params: Any
) -> list[Any]:
    async with session_factory() as session:
        return list(await session.execute(text(query), params))


BY_ID = "SELECT * FROM contribution WHERE id = :id"


async def contributions_of_people(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[Any]:
    """The contributions of persons' accounts (a bot's are an import's)."""
    return await rows(
        session_factory,
        "SELECT c.* FROM contribution c JOIN app_user u ON u.id = c.contributor_id"
        " WHERE u.kind = 'human' ORDER BY c.created_at, c.id",
    )


# --- Submitting ---------------------------------------------------------------------------------

SECRET = "contenu-du-fichier-joint"  # what a refused request sent, never echoed

Change = Callable[[dict[str, Any]], dict[str, Any]]


def _without(key: str) -> Change:
    return lambda body: {name: value for name, value in body.items() if name != key}


def _source(**changes: Any) -> Change:
    return lambda body: body | {"source": body["source"] | changes}


REFUSED: list[tuple[str, Change, list[Any]]] = [
    ("no-source", _without("source"), ["body", "source"]),
    (
        "no-url",
        lambda body: body | {"source": {"kind": "press_article"}},
        ["body", "source", "url"],
    ),
    ("empty-url", _source(url=""), ["body", "source", "url"]),
    ("blank-url", _source(url="   "), ["body", "source", "url"]),
    ("data-url", _source(url=f"data:text/plain;base64,{SECRET}"), ["body", "source", "url"]),
    ("file-url", _source(url=f"file:///home/{SECRET}.mp3"), ["body", "source", "url"]),
    ("a-file", lambda body: body | {"file": SECRET}, ["body"]),
    ("an-attachment", lambda body: body | {"attachment": {"name": SECRET}}, ["body"]),
    ("a-media-in-the-source", _source(media=SECRET), ["body", "source"]),
    ("an-impossible-date", lambda body: body | {"spoken_at": "2026-02-30"}, ["body", "spoken_at"]),
    # S21-E2 (ADR-0034 point 13): an address of X is a tweet's, and a copy of X is refused.
    ("an-x-profile", _source(url=f"https://x.com/{SECRET}"), ["body", "source", "url"]),
    (
        "a-copy-of-x",
        _source(url=f"https://nitter.net/{SECRET}/status/1890000000000000001"),
        ["body", "source", "url"],
    ),
]


# S20-T10 (criterion 1): a statement comes with the address of its source, never with a file:
# without a usable address, or with a file, nothing is stored and nothing sent is echoed.
async def test_a_submission_without_a_url_or_with_a_file_is_refused(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        answers = {
            name: await client.post(PATH, json=change(proposal(persons.active)))
            for name, change, _ in REFUSED
        }
        # A form that uploads: a file in place of a body of JSON.
        uploaded = await client.post(
            PATH,
            data={"text": QUOTE},
            files={"media": ("discours.mp3", SECRET.encode(), "audio/mpeg")},
        )
        # A body over the limit is refused before it is read.
        too_large = await client.post(PATH, json=proposal(persons.active, text="a" * 200_000))

    for name, _, location in REFUSED:
        answer = answers[name]
        assert answer.status_code == 422, (name, answer.text)
        assert answer.headers["content-type"] == PROBLEM_JSON
        assert answer.headers["cache-control"] == "no-store", name
        assert answer.headers["x-robots-tag"] == "noindex", name
        assert [issue["loc"] for issue in answer.json()["errors"]] == [location], name
        assert SECRET not in answer.text, name
        assert "2026-02-30" not in answer.text, name
    assert uploaded.status_code == 422, uploaded.text
    assert SECRET not in uploaded.text
    assert too_large.status_code == 413, too_large.text
    assert await contributions_of_people(session_factory) == []


# S20-T11 (criterion 2): a signed-in account proposes a statement; it waits, as an entry of the
# format, for the checks of S21. No source and no statement are written before them.
async def test_a_signed_in_account_submits_a_statement(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    sent = proposal(
        persons.active,
        source={
            "url": "https://WWW.Journal-Exemple.fr/politique/article-42?utm_source=x#haut",
            "kind": "press_article",
        },
    )
    async with api() as client:
        await signed_up(client, mailer)
        answer = await client.post(PATH, json=sent)

    assert answer.status_code == 201, answer.text
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-robots-tag"] == "noindex"
    created = answer.json()
    assert answer.headers["location"] == f"{PATH}/{created['id']}"
    [row] = await contributions_of_people(session_factory)
    assert datetime.fromisoformat(created.pop("created_at")) == row.created_at
    assert created == {
        "id": str(row.id),
        "kind": "add_statement",
        "version": 1,
        "status": "submitted",
        "decided_at": None,
        "person": {"id": str(persons.active.id), "name": "Personne Exemple"},
        "text": QUOTE,
        "language": "fr",
        "spoken_at": "2026-11",
        "source": {"url": URL, "kind": "press_article"},
        "timestamp": None,
        # Waiting for its checks, not yet tried (S21).
        "attempts": 0,
        "checks": [],
        "statement_id": None,
        "decision": None,  # a moderator's (S25)
        "appeal": None,  # the contributor's, of that decision (S25c)
        "batch_id": None,  # the batch that published it (S37): sent alone, none
    }
    [account] = await rows(session_factory, "SELECT id FROM app_user WHERE kind = 'human'")
    assert (row.contributor_id, row.kind, row.status) == (account.id, "add_statement", "submitted")
    assert (row.payload_schema_version, row.target_type, row.decided_at) == (1, None, None)
    # What waits is the entry the pipeline will write, as an import's.
    assert EntryV1.model_validate(row.payload) == proposal_entry(
        StatementProposal(
            text=QUOTE,
            language="fr",
            source_url=URL,
            source_kind=SourceKind.PRESS_ARTICLE,
            spoken_at=PartialDate(date(2026, 11, 1), DatePrecision.MONTH),
        ),
        wikidata_qid="Q987654321",
        submitted_at=row.created_at,
        max_quote_chars=3000,
    )
    assert await rows(session_factory, "SELECT id FROM source") == []
    assert await rows(session_factory, "SELECT id FROM statement") == []


# S20-T12: only a person of the site may be named. A person that does not exist, one proposed and
# not reviewed, one refused: the same answer, which says nothing of which it is.
async def test_a_person_that_cannot_be_chosen_is_refused_the_same_way(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    unknown = Person(
        id=PersonId(uuid7()),
        display_name="Personne Inconnue",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid="Q987654323",
    )
    async with api() as client:
        await signed_up(client, mailer)
        answers = [
            await client.post(PATH, json=proposal(person))
            for person in (unknown, persons.proposed, persons.rejected)
        ]

    bodies = []
    for answer in answers:
        assert answer.status_code == 422, answer.text
        body = answer.json()
        del body["request_id"]
        bodies.append(body)
    assert bodies[0]["errors"] == [
        {
            "loc": ["body", "person_id"],
            "msg": "choose a person of the site",
            "type": "unknown_person",
        }
    ]
    assert bodies[1] == bodies[0]
    assert bodies[2] == bodies[0]
    assert await contributions_of_people(session_factory) == []


# S24-A1 (criterion 2, with the site's texts): a refusal by a rule names it in a fixed word, the
# ``type`` of its issue, on the field it is about; the site says it in plain French. Nothing sent
# is echoed.
async def test_a_refusal_names_a_fixed_reason(
    api: Api, mailer: RecordingMailer, persons: Persons
) -> None:
    refused = {
        "not_public": (_source(url="http://192.168.1.20/page"), ["body", "source", "url"]),
        "not_a_tweet": (_source(url=f"https://x.com/{SECRET}"), ["body", "source", "url"]),
        "empty": (lambda body: body | {"text": "   "}, ["body", "text"]),
        "moment_missing": (_source(kind="video"), ["body", "timestamp"]),
        "malformed": (lambda body: body | {"language": "FR"}, ["body", "language"]),
    }
    async with api() as client:
        await signed_up(client, mailer)
        answers = {
            reason: await client.post(PATH, json=change(proposal(persons.active)))
            for reason, (change, _) in refused.items()
        }
        unknown = await client.post(PATH, json=proposal(persons.proposed))

    for reason, (_, location) in refused.items():
        answer = answers[reason]
        assert answer.status_code == 422, (reason, answer.text)
        [issue] = answer.json()["errors"]
        assert (issue["loc"], issue["type"]) == (location, reason)
        assert SECRET not in answer.text
    assert unknown.json()["errors"][0]["type"] == "unknown_person"


OLDER_TERMS = "2026-12-16"  # the CGU of S19, before contributions opened


# S24-A2: the CGU that open contributions are accepted before a contribution; an account that
# accepted an older version is answered 409 on the version, and nothing is written.
async def test_an_account_on_older_terms_accepts_them_before_contributing(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        with monkeypatch.context() as patched:
            patched.setattr("paroles.application.accounts.TERMS_VERSION", OLDER_TERMS)
            await signed_up(client, mailer, terms_version=OLDER_TERMS)
        refused = await client.post(PATH, json=proposal(persons.active))
        nothing = await contributions_of_people(session_factory)
        await client.post("/v1/account/terms", json={"terms_version": TERMS_VERSION})
        accepted = await client.post(PATH, json=proposal(persons.active))

    assert refused.status_code == 409, refused.text
    assert refused.headers["cache-control"] == "no-store"
    assert refused.json()["errors"] == [
        {"loc": ["body", "terms_version"], "msg": "outdated", "type": "outdated"}
    ]
    assert nothing == []
    assert accepted.status_code == 201, accepted.text


# S25-a18: a moderator's account is the moderation's, never a contributor's (ADR-0036): it
# neither accepts the CGU, nor proposes words or a person, nor shows or hides a public profile
# it does not have; nothing is written.
async def test_a_moderator_account_does_not_contribute(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
    uow_factory: Callable[[], SqlUnitOfWork],
) -> None:
    address = "moderatrice@example.org"
    sealed = seal_address(address, cipher=FernetCipher(PII_KEY), key=AUTH_SECRET)
    await add_moderator(
        uow_factory(),
        "modo-exemple",
        now=lambda: datetime.now(UTC),
        secret=AUTH_SECRET,
        address=sealed,
    )
    page = "https://www.mairie-exemple.fr/la-maire"

    async with api() as client:
        token = await link_for(client, mailer, "/v1/auth/login-link", {"email": address})
        assert (await client.post("/v1/auth/session", json={"token": token})).status_code == 200
        answers = [
            await client.post("/v1/account/terms", json={"terms_version": TERMS_VERSION}),
            await client.post(PATH, json=proposal(persons.active)),
            await client.post(
                "/v1/persons",
                json={"name": "Paule Exemple", "public_role": "Maire.", "source": {"url": page}},
            ),
        ]
        profile = await client.post("/v1/account/profile", json={"public_profile": False})

    assert profile.status_code == 403, profile.text
    assert profile.json()["detail"] == "A moderator account has no public profile."
    for refused in answers:
        assert refused.status_code == 403, refused.text
        assert refused.headers["content-type"] == PROBLEM_JSON
        assert refused.json()["detail"] == "A moderator account does not contribute."
        assert refused.headers["cache-control"] == "no-store"
    async with session_factory() as session:
        assert (await session.scalar(text("SELECT count(*) FROM contribution"))) == 0
        assert (await session.scalar(text("SELECT count(*) FROM terms_acceptance"))) == 0
        assert (await session.scalar(text("SELECT bool_and(public_profile) FROM app_user"))) is True
        changed = "SELECT count(*) FROM audit_event WHERE action = 'app_user.profile_changed'"
        assert (await session.scalar(text(changed))) == 0


VIDEO = "https://video-exemple.fr/emission/12"
MOMENT = {"start_ms": 61_000, "end_ms": 75_500}


# S20 review (D3 through the API): words in an audio or a video come with their moment, which is
# kept in the entry and shown back; a moment is refused when it is missing, out of the day or
# given for a text, on the field the form showed.
async def test_words_in_a_video_are_submitted_with_their_moment(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    video = {"url": VIDEO, "kind": "video"}
    async with api() as client:
        await signed_up(client, mailer)
        answer = await client.post(
            PATH, json=proposal(persons.active, source=video, timestamp=MOMENT)
        )
        shown = await client.get(f"{PATH}/{answer.json().get('id')}")
        refused = {
            ("timestamp",): [
                proposal(persons.active, source={"url": VIDEO, "kind": "audio"}),
                proposal(persons.active, timestamp=MOMENT),  # a press article
            ],
            ("timestamp", "end_ms"): [
                proposal(
                    persons.active,
                    source=video,
                    timestamp={"start_ms": 0, "end_ms": 24 * 3_600_000 + 1},
                )
            ],
        }
        refusals = {
            field: [await client.post(PATH, json=body) for body in bodies]
            for field, bodies in refused.items()
        }

    assert answer.status_code == 201, answer.text
    assert answer.json()["source"] == video
    assert answer.json()["timestamp"] == MOMENT
    assert shown.status_code == 200, shown.text
    assert shown.json()["timestamp"] == MOMENT
    [row] = await contributions_of_people(session_factory)
    assert (
        EntryV1.model_validate(row.payload).locator
        == proposal_entry(
            StatementProposal(
                text=QUOTE,
                language="fr",
                source_url=VIDEO,
                source_kind=SourceKind.VIDEO,
                timestamp=MediaSpan(start_ms=61_000, end_ms=75_500),
            ),
            wikidata_qid="Q987654321",
            submitted_at=row.created_at,
            max_quote_chars=3000,
        ).locator
    )
    for field, answers in refusals.items():
        for refusal in answers:
            assert refusal.status_code == 422, refusal.text
            assert [issue["loc"] for issue in refusal.json()["errors"]] == [["body", *field]]


# --- Following one's contributions --------------------------------------------------------------


async def submitted(client: Any, persons: Persons, text_: str) -> dict[str, Any]:
    answer = await client.post(PATH, json=proposal(persons.active, text=text_))
    assert answer.status_code == 201, answer.text
    created: dict[str, Any] = answer.json()
    return created


# S20-T13: an account follows what it proposed, newest first, a page at a time; never another's.
async def test_a_contributor_lists_only_their_own_contributions(
    api: Api, mailer: RecordingMailer, persons: Persons
) -> None:
    async with api() as camille, api() as dominique:
        await signed_up(camille, mailer)
        await signed_up(dominique, mailer, email="dominique@example.org", handle="dominique")
        first = await submitted(camille, persons, "Premiers mots inventés pour le test.")
        others = await submitted(dominique, persons, "Mots inventés d'un autre compte.")
        second = await submitted(camille, persons, "Deuxièmes mots inventés pour le test.")
        third = await submitted(camille, persons, "Troisièmes mots inventés pour le test.")

        page = await camille.get(PATH, params={"limit": 2})
        cursor = page.json()["next_cursor"]
        last = await camille.get(PATH, params={"limit": 2, "cursor": cursor})
        theirs = await dominique.get(PATH)
        everything = await camille.get(PATH)
        refused = await camille.get(PATH, params={"cursor": "pas-un-curseur"})

    for answer in (page, last, theirs, everything):
        assert answer.status_code == 200, answer.text
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["x-robots-tag"] == "noindex"
    assert page.json()["items"] == [third, second]
    assert isinstance(cursor, str)
    assert last.json() == {"items": [first], "next_cursor": None}
    assert theirs.json() == {"items": [others], "next_cursor": None}
    assert everything.json() == {"items": [third, second, first], "next_cursor": None}
    assert third["person"] == {"id": str(persons.active.id), "name": "Personne Exemple"}
    assert refused.status_code == 422
    assert refused.headers["cache-control"] == "no-store"
    assert "pas-un-curseur" not in refused.text


def unknown(answer: Any) -> dict[str, Any]:
    """An answer of not found, but for what differs with each request: its id and its path."""
    assert answer.status_code == 404, answer.text
    assert answer.headers["cache-control"] == "no-store"
    body: dict[str, Any] = answer.json()
    del body["request_id"], body["instance"]
    return body


# S20-T14: a contribution is shown to its contributor only; to another account it is not there.
async def test_a_contribution_is_shown_only_to_its_contributor(
    api: Api, mailer: RecordingMailer, persons: Persons
) -> None:
    async with api() as camille, api() as dominique:
        await signed_up(camille, mailer)
        await signed_up(dominique, mailer, email="dominique@example.org", handle="dominique")
        mine = await submitted(camille, persons, "Mots inventés pour le test.")
        own = await camille.get(f"{PATH}/{mine['id']}")
        others = await dominique.get(f"{PATH}/{mine['id']}")
        nowhere = await dominique.get(f"{PATH}/{uuid7()}")
        malformed = await camille.get(f"{PATH}/pas-un-identifiant")

    assert own.status_code == 200, own.text
    assert own.headers["cache-control"] == "no-store"
    assert own.headers["x-robots-tag"] == "noindex"
    assert own.json() == mine
    assert unknown(others) == unknown(nowhere)
    assert mine["id"] not in others.text.replace(others.json()["instance"], "")
    assert malformed.status_code == 422


# --- Withdrawing ---------------------------------------------------------------------------------


def withdrawal(contribution: dict[str, Any] | str) -> str:
    found = contribution if isinstance(contribution, str) else contribution["id"]
    return f"{PATH}/{found}/withdrawal"


# S20-T15 (criterion 3): a contribution can be withdrawn while it waits for its checks, and S25
# while it waits for a moderator; once its checks run, once decided, or once withdrawn, it stays
# as it is. What it proposed never changes.
async def test_a_contributor_withdraws_a_contribution_until_it_is_decided(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as camille, api() as dominique:
        await signed_up(camille, mailer)
        await signed_up(dominique, mailer, email="dominique@example.org", handle="dominique")
        waiting = await submitted(camille, persons, "Mots inventés qui attendent.")
        held = await submitted(camille, persons, "Mots inventés qu'un modérateur lira.")
        checked = {
            status: await submitted(camille, persons, f"Mots inventés, {status}.")
            for status in ("auto_checking", "published", "rejected")
        }
        async with session_factory() as session:
            for status, contribution in {"awaiting_review": held, **checked}.items():
                await session.execute(
                    text("UPDATE contribution SET status = :status WHERE id = :id"),
                    {"status": status, "id": contribution["id"]},
                )
            await session.commit()
        [before] = await rows(session_factory, BY_ID, id=waiting["id"])

        by_another = await dominique.post(withdrawal(waiting))
        nowhere = await dominique.post(withdrawal(str(uuid7())))
        withdrawn = await camille.post(withdrawal(waiting))
        again = await camille.post(withdrawal(waiting))
        taken_back = await camille.post(withdrawal(held))
        too_late = {
            status: await camille.post(withdrawal(each)) for status, each in checked.items()
        }
        listed = await camille.get(PATH)

    assert unknown(by_another) == unknown(nowhere)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.headers["cache-control"] == "no-store"
    answer = withdrawn.json()
    assert answer["status"] == "withdrawn"
    assert answer["decided_at"] is not None
    assert answer["attempts"] is None  # it no longer waits
    assert {**answer, "status": "submitted", "decided_at": None, "attempts": 0} == waiting
    for refused in (again, *too_late.values()):
        assert refused.status_code == 409, refused.text
        assert refused.headers["cache-control"] == "no-store"
    assert taken_back.status_code == 200, taken_back.text
    assert taken_back.json()["status"] == "withdrawn"
    [after] = await rows(session_factory, BY_ID, id=waiting["id"])
    assert (after.status, after.decision_reason) == ("withdrawn", "withdrawn by its contributor")
    [after_review] = await rows(session_factory, BY_ID, id=held["id"])
    assert (after_review.status, after_review.decision_reason) == (
        "withdrawn",
        "withdrawn by its contributor",
    )
    assert after.decided_at == datetime.fromisoformat(answer["decided_at"])
    assert (after.payload, after.created_at, after.kind) == (
        before.payload,
        before.created_at,
        before.kind,
    )
    statuses = {item["id"]: item["status"] for item in listed.json()["items"]}
    assert statuses == {waiting["id"]: "withdrawn", held["id"]: "withdrawn"} | {
        each["id"]: status for status, each in checked.items()
    }


# --- What waits for what ------------------------------------------------------------------------


def words(text_: str) -> StatementProposal:
    return StatementProposal(
        text=text_, language="fr", source_url=URL, source_kind=SourceKind.PRESS_ARTICLE
    )


async def a_session(session_factory: async_sessionmaker[AsyncSession], user: AppUser) -> None:
    now = datetime.now(UTC)
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.sessions.add(
            UserSession(
                id=SessionId(uuid7()),
                user_id=user.id,
                token_hash="0" * 64,
                created_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
        await uow.commit()


# S20-T16 (the lock rule, ADR-0033): every change to the contributions of an account first holds
# the account. Two changes of one account are made one after the other (its quota counts right:
# what waited counts what it waited for; a deletion never passes between); two accounts never
# wait for each other.
async def test_changes_to_the_contributions_of_one_account_wait_for_each_other(
    session_factory: async_sessionmaker[AsyncSession], persons: Persons
) -> None:
    camille = await an_account(session_factory)
    dominique = await an_account(session_factory, email="dominique@example.org", handle="dominique")
    direct = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000)
    person = persons.active.id
    earlier = await direct.submit(camille, person_id=person, proposal=words("Mots d'avant."))
    holding_uow, reached, go = paused(session_factory)
    holding = asyncio.create_task(
        Contributions(holding_uow, max_quote_chars=3000).submit(
            camille, person_id=person, proposal=words("Mots qui tiennent le compte.")
        )
    )
    await reached.wait()  # written, not committed

    # Allowed two in its window: the one held is its second.
    two = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000, limit=2)
    waiting = [
        asyncio.create_task(
            two.submit(camille, person_id=person, proposal=words("Mots qui attendent."))
        ),
        asyncio.create_task(direct.withdraw(camille, earlier.contribution.id)),
    ]
    elsewhere = await asyncio.wait_for(
        direct.submit(dominique, person_id=person, proposal=words("Mots d'un autre compte.")),
        timeout=10,
    )
    # What only points at the account is written meanwhile: a sign-in on another device.
    await asyncio.wait_for(a_session(session_factory, camille), timeout=10)
    await waiting_for_the_account(session_factory, 2)  # each change of the same account
    assert [task.done() for task in waiting] == [False, False]
    go.set()

    held, after, withdrawn = await asyncio.wait_for(
        asyncio.gather(holding, *waiting, return_exceptions=True), timeout=30
    )
    assert isinstance(held, ContributionView), held
    # Counted once the second was written: a third is one too many.
    assert isinstance(after, RateLimitedError), after
    assert isinstance(withdrawn, ContributionView), withdrawn
    assert withdrawn.contribution.status.value == "withdrawn"
    assert elsewhere.contribution.contributor_id == dominique.id


# S20-T17: an account sends at most PAROLES_CONTRIBUTION_LIMIT contributions in its window,
# withdrawn ones included (withdrawing frees no room); over it, it is told when to come back.
# Another account has its own.
async def test_a_contributor_over_the_quota_waits(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api(contribution_limit=1) as camille, api(contribution_limit=1) as dominique:
        await signed_up(camille, mailer)
        await signed_up(dominique, mailer, email="dominique@example.org", handle="dominique")
        first = await submitted(camille, persons, "Premiers mots inventés.")
        withdrawn = await camille.post(withdrawal(first))
        over = await camille.post(PATH, json=proposal(persons.active, text="Mots de trop."))
        theirs = await dominique.post(PATH, json=proposal(persons.active, text="Autres mots."))

    assert withdrawn.status_code == 200, withdrawn.text
    assert over.status_code == 429, over.text
    assert over.headers["content-type"] == PROBLEM_JSON
    assert over.headers["cache-control"] == "no-store"
    wait = int(over.headers["retry-after"])
    assert 0 < wait <= 24 * 3600
    assert over.json()["retry_after_s"] == wait
    assert "Mots de trop" not in over.text
    assert theirs.status_code == 201, theirs.text
    assert len(await contributions_of_people(session_factory)) == 2


# S21-D23 (ADR-0009, ADR-0034 point 5): a regular account may send more in its window than a new
# one (PAROLES_CONTRIBUTION_LIMIT_REGULAR, 100, against PAROLES_CONTRIBUTION_LIMIT, 20). Its tier
# is the worker's, read from its record when it submits: a refusal makes it new again.
async def test_a_regular_account_has_a_higher_quota(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    limits = {"contribution_limit": 1, "contribution_limit_regular": 2}
    # Without an age nor a count to reach, an account without a setback is regular.
    lenient = limits | {
        "contributor_regular_min_age_days": 0,
        "contributor_regular_min_published": 0,
    }
    sent: dict[str, list[int]] = {"new": [], "regular": [], "refused": []}

    async def send(client: Any, who: str) -> None:
        text_ = f"Mots inventés, envoi {len(sent[who]) + 1}."
        answer = await client.post(PATH, json=proposal(persons.active, text=text_))
        sent[who].append(answer.status_code)

    async with api(**limits) as camille, api(**lenient) as dominique, api(**lenient) as eden:
        await signed_up(camille, mailer)
        await signed_up(dominique, mailer, email="dominique@example.org", handle="dominique")
        await signed_up(eden, mailer, email="eden@example.org", handle="eden")
        for _ in range(2):
            await send(camille, "new")
        for _ in range(3):
            await send(dominique, "regular")
        await send(eden, "refused")
        async with session_factory() as session:
            await session.execute(
                text(
                    "UPDATE contribution c SET status = 'auto_rejected', decided_at = now()"
                    " FROM app_user u WHERE u.id = c.contributor_id AND u.handle = 'eden'"
                )
            )
            await session.commit()
        await send(eden, "refused")

    assert sent == {"new": [201, 429], "regular": [201, 201, 429], "refused": [201, 429]}


# --- The deletion of an account ----------------------------------------------------------------


BY_DELETION = "withdrawn: its account was deleted"


# S20-T18 (ADR-0032, 12), S25-a35: a deleted account sends nothing more to be checked, nor to
# be decided by a moderator. What still waits for its checks or for a moderator is withdrawn;
# what its checks already took stays, under the anonymous handle, as it is.
async def test_deleting_an_account_withdraws_what_waits_for_checks_or_a_moderator(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        waiting = [await submitted(client, persons, f"Mots qui attendent, {n}.") for n in (1, 2)]
        checking = await submitted(client, persons, "Mots que les vérifications ont pris.")
        held = await submitted(client, persons, "Mots qui attendent un modérateur.")
        waiting.append(held)
        async with session_factory() as session:
            for each, status in ((checking, "auto_checking"), (held, "awaiting_review")):
                await session.execute(
                    text("UPDATE contribution SET status = :status WHERE id = :id"),
                    {"id": each["id"], "status": status},
                )
            await session.commit()
        before = {row.id: row for row in await contributions_of_people(session_factory)}
        deleted = await client.post("/v1/account/deletion", json={"handle": HANDLE})

    assert deleted.status_code == 204, deleted.text
    after = {row.id: row for row in await contributions_of_people(session_factory)}
    assert after.keys() == before.keys()
    for each in waiting:
        row = after[UUID(each["id"])]
        assert (row.status, row.decision_reason) == ("withdrawn", BY_DELETION)
        assert row.decided_at is not None
    assert after[UUID(checking["id"])].status == "auto_checking"
    assert after[UUID(checking["id"])].decided_at is None
    for found, row in after.items():
        assert (row.payload, row.created_at, row.contributor_id) == (
            before[found].payload,
            before[found].created_at,
            before[found].contributor_id,
        )


# S21 (ADR-0034, point 11): every transition of a contribution is in the audit, the two
# withdrawals of S20 included: who, which contribution, from what to what; nothing it says.
async def test_every_withdrawal_is_in_the_audit_without_personal_data(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        mine = await submitted(client, persons, "Mots que leur auteur retire lui-même.")
        withdrawn = await client.post(f"{PATH}/{mine['id']}/withdrawal")
        waiting = await submitted(client, persons, "Mots retirés avec le compte supprimé.")
        [account] = await rows(session_factory, "SELECT id FROM app_user WHERE kind = 'human'")
        await client.post("/v1/account/deletion", json={"handle": HANDLE})

    assert withdrawn.status_code == 200, withdrawn.text
    events = await rows(
        session_factory,
        "SELECT actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action = 'contribution.withdrawn' ORDER BY created_at, id",
    )
    change = {"from": "submitted", "to": "withdrawn"}
    assert [(e.actor_id, e.target_type, str(e.target_id), e.details) for e in events] == [
        (account.id, "contribution", mine["id"], change),
        (account.id, "contribution", waiting["id"], change),
    ]
    said = " ".join(str(event.details) for event in events).lower()
    assert not any(word in said for word in (HANDLE, "mots", "example"))


# S20-T19 (the lock rule, ADR-0033): a change that passed its session check, then waited behind
# the deletion of its account, finds the account deleted: refused as signed out, nothing written.
async def test_a_change_waiting_behind_the_deletion_of_its_account_is_refused(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await signed_up(client, mailer)
        waiting = await submitted(client, persons, "Mots qui attendent.")
        [account] = await rows(session_factory, "SELECT id FROM app_user WHERE kind = 'human'")
        deleting_uow, reached, go = paused(session_factory)
        deleting = asyncio.create_task(
            DeleteAccount(deleting_uow, secret=AUTH_SECRET).run(account.id, by=account.id)
        )
        await reached.wait()  # the deletion is written, not committed

        changes = [
            asyncio.create_task(client.post(PATH, json=proposal(persons.active, text="Mots."))),
            asyncio.create_task(client.post(withdrawal(waiting))),
        ]
        # Both passed their session check (it reads without waiting), and wait for the account.
        await waiting_for_the_account(session_factory, 2)
        assert [task.done() for task in changes] == [False, False]
        go.set()
        submission, withdrawn = await asyncio.wait_for(asyncio.gather(*changes), timeout=30)

    assert (await deleting).done
    for answer in (submission, withdrawn):
        assert answer.status_code == 401, answer.text
        assert answer.headers["cache-control"] == "no-store"
    [row] = await contributions_of_people(session_factory)
    assert (row.status, row.decision_reason) == ("withdrawn", BY_DELETION)


# --- What the checks decided ----------------------------------------------------------------------

MORE = "Nous en parlerons au conseil le mois prochain."
WAITING_URL = "https://www.journal-fictif.fr/politique/un-autre-article"


def a_worker(
    session_factory: async_sessionmaker[AsyncSession], folder: Path, fetcher: FakeFetcher
) -> VerifyContributions:
    """The worker of the checks on the test database, with a fake fetcher, on the real clock."""
    return VerifyContributions(
        lambda: SqlUnitOfWork(session_factory),
        fetcher=fetcher,
        tweets=FakeTweets(),
        reader=InProcessReader(),
        snapshots=FileSnapshotStore(folder),
        publishers=RegisteredPublishers((MEDIA,)),
        writer=EntryWriter(publishers={MEDIA.domain: MEDIA}),
        policy=RetryPolicy(),
        tier_rule=TierRule(),
        work_timeout_s=30.0,
        engine_version="9.9.9",
        clock=lambda: datetime.now(UTC),
    )


def check(kind: str, result: str, code: str | None) -> dict[str, Any]:
    return {"kind": kind, "result": result, "code": code}


FOUND_ON_A_KNOWN_SITE = [
    check("schema_valid", "pass", "valid"),
    check("url_reachable", "pass", "reachable"),
    check("text_match", "pass", "verbatim"),
    check("archive_created", "pass", "staged"),
    check("publisher_allowlist", "pass", "registered"),
    check("public_figure", "pass", "active_person"),
]


# S21-D22 (ADR-0034, points 7, 12 and 17): the contributor follows the checks of a contribution:
# those of its last decision (kind, result, a public code), the statement it published, the
# attempts while it waits. Never the text of the page, a score, the details of a check nor an
# internal code: the duplicate check shows only its public refusal.
async def test_the_contributor_sees_the_checks_and_the_published_statement(
    api: Api,
    mailer: RecordingMailer,
    persons: Persons,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    await seed_bot_users(SqlUnitOfWork(session_factory), lambda: datetime.now(UTC))
    fetcher = FakeFetcher(
        {
            KNOWN: received(KNOWN, article(f"{QUOTE} {MORE}")),
            WAITING_URL: FetchFailure(FetchOutcome.TRANSIENT, "http_503"),
        }
    )
    on_the_page = {"url": KNOWN, "kind": "press_article"}
    async with api() as client:
        await signed_up(client, mailer)
        sent = {
            name: (await client.post(PATH, json=proposal(persons.active, **changes))).json()["id"]
            for name, changes in {
                "published": {"source": on_the_page},
                "refused": {"source": on_the_page},  # the same words, once public
                "held": {"source": on_the_page, "text": f"{QUOTE} {MORE}"},  # adds words
                "retried": {"source": on_the_page | {"url": WAITING_URL}},
            }.items()
        }
        await a_worker(session_factory, tmp_path, fetcher).run_once()
        sent["new"] = (await client.post(PATH, json=proposal(persons.active))).json()["id"]
        one_by_one = {name: await client.get(f"{PATH}/{found}") for name, found in sent.items()}
        listed = await client.get(PATH)

    shown = {name: answer.json() for name, answer in one_by_one.items()}
    for answer in one_by_one.values():
        assert answer.status_code == 200, answer.text
    assert listed.json()["items"] == [shown[name] for name in reversed(sent)]
    [statement] = await rows(session_factory, "SELECT id, contribution_id FROM statement")
    assert str(statement.contribution_id) == sent["published"]
    progress = {
        name: (each["status"], each["statement_id"], each["attempts"])
        for name, each in shown.items()
    }
    assert progress == {
        "published": ("published", str(statement.id), None),
        "refused": ("auto_rejected", None, None),
        "held": ("awaiting_review", None, None),
        "retried": ("submitted", None, 1),
        "new": ("submitted", None, 0),
    }
    assert shown["published"]["checks"] == FOUND_ON_A_KNOWN_SITE
    already = check("duplicate", "fail", "already_present")
    assert shown["refused"]["checks"] == [
        *FOUND_ON_A_KNOWN_SITE[:4],
        already,
        *FOUND_ON_A_KNOWN_SITE[4:],
    ]
    # Held for an overlap with a public statement: why stays with the moderators.
    assert shown["held"]["checks"] == FOUND_ON_A_KNOWN_SITE
    assert shown["retried"]["checks"] == shown["new"]["checks"] == []
    said = listed.text
    for hidden in (TITLE, "Commentaires", "http_503", "overlap", "extends_public", "reasons"):
        assert hidden not in said, hidden
    for field in ("score", "details", "engine", "method", "reader", "statements"):
        assert f'"{field}"' not in said, field


# S24-A4 (ADR-0032 point 13): the export of an account holds its contributions, whatever became
# of them: what each proposed, as it was kept, where it stands, and the checks of its last
# decision. Never another account's.
async def test_the_export_holds_the_accounts_contributions(
    api: Api, mailer: RecordingMailer, persons: Persons
) -> None:
    page = "https://www.mairie-exemple.fr/la-maire"
    async with api() as client:
        await signed_up(client, mailer, email="dominique@example.org", handle="dominique")
        await client.post(PATH, json=proposal(persons.active, text="Mots d'un autre compte."))
        await client.post("/v1/auth/logout")
        await signed_up(client, mailer)
        statement = (await client.post(PATH, json=proposal(persons.active))).json()
        person = (
            await client.post(
                "/v1/persons",
                json={"name": "Paule Exemple", "public_role": "Maire.", "source": {"url": page}},
            )
        ).json()
        await client.post(f"{PATH}/{person['id']}/withdrawal")
        exported = (await client.post("/v1/account/export")).json()

    assert [
        (each["id"], each["kind"], each["version"], each["status"])
        for each in exported["contributions"]
    ] == [
        (statement["id"], "add_statement", 1, "submitted"),
        (person["id"], "add_person", 1, "withdrawn"),
    ]
    sent, proposed = exported["contributions"]
    assert set(sent) == {
        "id",
        "kind",
        "version",
        "status",
        "created_at",
        "decided_at",
        "payload",
        "checks",
        "batch_id",
    }
    assert (sent["payload"]["text"], sent["payload"]["source"]["url"]) == (QUOTE, URL)
    assert sent["checks"] == []
    assert proposed["payload"]["name"] == "Paule Exemple"
    assert proposed["decided_at"] is not None
    assert "Mots d'un autre compte." not in json.dumps(exported)
