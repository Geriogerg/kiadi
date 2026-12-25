# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moderation of held contributions on the API (roadmap S25, ADR-0036).

A moderator signs in with the address of their account, lists the contributions the checks
held, reads one with its checks and its copy, previews what an approval would publish, then
approves or refuses it with both reasons. Only a moderator's session reaches these routes; a
change comes only from the site's origin; no answer is stored nor indexed. The contributions are
held by the worker itself, on fictional pages; fictional addresses and persons.
"""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import structlog
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.add_moderator import add_moderator, seal_address
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.notices import french_day
from paroles.application.reject_report import RejectReport
from paroles.domain.appeal import last_day
from paroles.domain.entities import Contribution, Person
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    ModerationActionKind,
    PersonKind,
    PersonStatus,
)
from paroles.domain.errors import DirectoryError
from paroles.domain.ids import ContributionId, PersonId, ReportId, StatementId, uuid7
from paroles.ports.repositories import ChangeContext

from .conftest import (
    AUTH_SECRET,
    COOKIE,
    EMAIL,
    HANDLE,
    PII_KEY,
    account_api,
    link_for,
    signed_up,
)
from .test_decide_persons import AN_REF, OTHER_QID, PAGE, QID, ROLE, FakeDirectory, item
from .test_review_contributions import (
    FACTS,
    GROUND,
    OUTSIDE,
    PAGE_PART,
    PART,
    REFUSED_FACTS,
    REFUSED_GROUND,
)
from .test_review_feedback import feedback_on, passages
from .test_verify_contributions import (
    KNOWN,
    ON_THE_PAGE,
    SECOND_SAID,
    TYPED,
    FakeFetcher,
    Site,
    article,
    received,
)

pytestmark = pytest.mark.integration

MODERATOR_EMAIL = "moderation-temoin@example.org"
MODERATOR_HANDLE = "modo-temoin"
SIGNED_UP = "dominique-temoin"  # the site's own account is camille-temoin
PATH = "/v1/moderation/contributions"
NOBODY = "018f0000-0000-7000-8000-000000000000"  # no contribution has this ID
APPROVAL = {"facts": FACTS, "ground": GROUND, "expected_text": PAGE_PART, "attestations": []}
REJECTION = {"facts": REFUSED_FACTS, "ground": REFUSED_GROUND}
PUBLISHERS = """publishers:
  - domain: journal-fictif.fr
    name: Journal fictif
    kind: media
    trust_tier: identified_media
    allowlisted_for_av: false
  - domain: x.com
    name: X
    kind: social_platform
    trust_tier: unverified
    allowlisted_for_av: false
"""

PERSONS = "/v1/moderation/persons"
PROPOSED = {
    "name": "Paule Exemple",
    "public_role": ROLE,
    "source": {"url": PAGE},
    "wikidata_qid": QID,
}
ACCEPTANCE = {
    "wikidata_qid": QID,
    "display_name": "Paule Exemple",
    "kind": "politician",
    "an_actor_ref": None,
    "facts": FACTS,
    "ground": GROUND,
}

Api = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
async def site(session_factory: async_sessionmaker[AsyncSession], tmp_path: Path) -> Site:
    return await Site(session_factory, tmp_path / "snapshots").open()


@pytest.fixture
def api(
    migrated_url: str, app_url: str, mailer: RecordingMailer, site: Site, tmp_path: Path
) -> Api:
    """An app with accounts that reads the worker's copies and a fictional registry."""
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(PUBLISHERS, encoding="utf-8")
    opened = account_api(migrated_url, app_url, mailer)

    @asynccontextmanager
    async def open_api(
        directory: FakeDirectory | None = None, **overrides: Any
    ) -> AsyncIterator[httpx.AsyncClient]:
        settings = {"registry_dir": registry, "snapshot_dir": site.folder} | overrides
        wikidata = FakeDirectory(item(), item(OTHER_QID)) if directory is None else directory
        async with opened(directory=wikidata, **settings) as client:
            yield client

    return open_api


async def held(site: Site, said: str = PART, *, page: str | None = None) -> ContributionId:
    """A contribution of the site's account the worker held for review."""
    contribution_id = await site.submit(KNOWN, said)
    shown = article() if page is None else page
    await site.worker(FakeFetcher({KNOWN: received(KNOWN, shown)})).run_once()
    assert (await site.contribution(contribution_id)).status == "awaiting_review"
    return contribution_id


async def a_moderator(session_factory: async_sessionmaker[AsyncSession]) -> None:
    sealed = seal_address(MODERATOR_EMAIL, cipher=FernetCipher(PII_KEY), key=AUTH_SECRET)
    await add_moderator(
        SqlUnitOfWork(session_factory),
        MODERATOR_HANDLE,
        lambda: datetime.now(UTC),
        secret=AUTH_SECRET,
        address=sealed,
    )


async def as_moderator(client: httpx.AsyncClient, mailer: RecordingMailer) -> str:
    """Sign in as the moderator: the token of the link it opened."""
    token = await link_for(client, mailer, "/v1/auth/login-link", {"email": MODERATOR_EMAIL})
    opened = await client.post("/v1/auth/session", json={"token": token})
    assert opened.status_code == 200, opened.text
    return token


def routes(contribution_id: str) -> list[tuple[str, str, Any]]:
    item = f"{PATH}/{contribution_id}"
    return [
        ("GET", PATH, None),
        ("GET", item, None),
        ("POST", f"{item}/preview", None),
        ("POST", f"{item}/approval", APPROVAL),
        ("POST", f"{item}/rejection", REJECTION),
    ]


def appeal_routes(appeal_id: str) -> list[tuple[str, str, Any]]:
    answer = {"answer": "uphold", "facts": FACTS, "ground": GROUND}
    return [
        ("GET", "/v1/moderation/appeals", None),
        ("GET", f"/v1/moderation/appeals/{appeal_id}", None),
        ("POST", f"/v1/moderation/appeals/{appeal_id}/decision", answer),
    ]


BATCHES = "/v1/moderation/batches"


def batch_routes(batch_id: str) -> list[tuple[str, str, Any]]:
    """The routes of the desk of the batches of entries (S37)."""
    item = f"{BATCHES}/{batch_id}"
    reasons = {"facts": FACTS, "ground": GROUND}
    decisions = ("approval", "refusal", "withdrawal", "restoration", "upholding")
    return [
        ("GET", BATCHES, None),
        ("GET", item, None),
        ("GET", f"{item}/entries", None),
        *(("POST", f"{item}/{decision}", reasons) for decision in decisions),
    ]


IMPORTS = "/v1/moderation/imports"


def import_routes(contribution_id: str) -> list[tuple[str, str, Any]]:
    """The routes of the desk of the entries of an import (S35b)."""
    item = f"{IMPORTS}/{contribution_id}"
    return [
        ("GET", IMPORTS, None),
        ("GET", item, None),
        ("POST", f"{item}/approval", REJECTION | {"seen": "0" * 64, "attestations": []}),
        ("POST", f"{item}/rejection", REJECTION),
    ]


def person_routes(contribution_id: str) -> list[tuple[str, str, Any]]:
    item = f"{PERSONS}/{contribution_id}"
    return [
        ("GET", PERSONS, None),
        ("GET", item, None),
        ("POST", f"{item}/preview", {"wikidata_qid": QID}),
        ("POST", f"{item}/acceptance", ACCEPTANCE),
        ("POST", f"{item}/rejection", REJECTION),
    ]


# S25-a44b (AC3): a moderator lists the held contributions, reads one with its checks and its
# copy, previews what an approval would publish, then approves one and refuses another with
# both reasons. What a decision cannot do is refused with a fixed word.
async def test_a_moderator_reads_previews_and_decides_held_contributions(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    part = await held(site, PART)
    outside = await held(site, OUTSIDE)
    await a_moderator(session_factory)

    async with api() as client:
        await as_moderator(client, mailer)
        listed = await client.get(PATH)
        item = await client.get(f"{PATH}/{part}")
        preview = await client.post(f"{PATH}/{part}/preview")
        approved = await client.post(f"{PATH}/{part}/approval", json=APPROVAL)
        unattested = await client.post(
            f"{PATH}/{outside}/approval", json=APPROVAL | {"expected_text": OUTSIDE}
        )
        stale = await client.post(f"{PATH}/{outside}/approval", json=APPROVAL)
        refused = await client.post(f"{PATH}/{outside}/rejection", json=REJECTION)
        again = await client.post(f"{PATH}/{outside}/rejection", json=REJECTION)
        unknown = await client.get(f"{PATH}/{NOBODY}")

    assert listed.status_code == 200, listed.text
    page = listed.json()
    assert [each["id"] for each in page["items"]] == [str(part), str(outside)]
    first = page["items"][0]
    assert (first["contributor_handle"], first["account_deleted"]) == (HANDLE, False)
    assert first["held_for"] == ["partial_sentence"]
    assert (first["text"], first["source_url"]) == (PART, KNOWN)
    assert first["person"]["id"] == str(site.person.id)
    assert page["next_cursor"] is None
    assert set(page) == {"items", "next_cursor"}  # the counts are the queue's (c58)
    assert item.status_code == 200, item.text
    read = item.json()
    assert read["entry"]["text"] == PART
    checks = {check["kind"]: check for check in read["checks"]}
    assert (checks["text_match"]["result"], checks["text_match"]["code"]) == (
        "needs_review",
        "partial_sentence",
    )
    assert read["evidence"]["final_url"] == KNOWN
    assert (read["overlaps"], read["decisions"]) == ([], [])
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert shown["basis"] == {
        "approvable": True,
        "text": PAGE_PART,
        "from_page": True,
        "needs": [],
        "refusal": None,
    }
    assert any(ON_THE_PAGE in paragraph for paragraph in shown["page"])
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "published"
    assert approved.json()["statement_id"] is not None
    assert unattested.status_code == 422, unattested.text
    assert stale.status_code == 409, stale.text
    assert refused.status_code == 200, refused.text
    assert (refused.json()["status"], refused.json()["statement_id"]) == ("rejected", None)
    assert again.status_code == 409, again.text
    assert unknown.status_code == 404, unknown.text
    for answer in (unattested, stale, again, unknown):
        assert answer.headers["content-type"] == "application/problem+json"


# S25-b11 (AC4): a moderator lists the persons proposed, reads one, previews a Wikidata item,
# then accepts the person under one of its labels and refuses another, with both reasons: the
# accepted person is found by the search box at once, and the contributor reads both decisions.
# What an acceptance cannot do is refused with a fixed word, next to its field.
async def test_a_moderator_lists_previews_and_decides_proposed_persons(
    api: Api, mailer: RecordingMailer, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await a_moderator(session_factory)
    async with api() as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        first = (await contributor.post("/v1/persons", json=PROPOSED)).json()["id"]
        second = (
            await contributor.post(
                "/v1/persons", json=PROPOSED | {"name": "Dominique Exemple", "wikidata_qid": None}
            )
        ).json()["id"]
        await as_moderator(moderator, mailer)
        listed = await moderator.get(PERSONS)
        read = await moderator.get(f"{PERSONS}/{first}")
        preview = await moderator.post(f"{PERSONS}/{first}/preview", json={"wikidata_qid": QID})
        missing = await moderator.post(
            f"{PERSONS}/{first}/preview", json={"wikidata_qid": "Q987654303"}
        )
        malformed = await moderator.post(f"{PERSONS}/{first}/preview", json={"wikidata_qid": "Q0"})
        typed = await moderator.post(
            f"{PERSONS}/{first}/acceptance", json=ACCEPTANCE | {"display_name": "Paule Exemplaire"}
        )
        accepted = await moderator.post(f"{PERSONS}/{first}/acceptance", json=ACCEPTANCE)
        known = await moderator.post(f"{PERSONS}/{second}/acceptance", json=ACCEPTANCE)
        refused = await moderator.post(f"{PERSONS}/{second}/rejection", json=REJECTION)
        again = await moderator.post(f"{PERSONS}/{second}/rejection", json=REJECTION)
        unknown = await moderator.get(f"{PERSONS}/{NOBODY}")
        found = await contributor.get("/v1/persons", params={"q": "paule exemple"})
        mine = await contributor.get(f"/v1/contributions/{first}")
        theirs = await contributor.get(f"/v1/contributions/{second}")

    assert_listed(listed, read, [first, second])
    assert preview.status_code == 200, preview.text
    assert preview.json() == {
        "wikidata_qid": QID,
        "in_wikidata": True,
        "human": True,
        "names": ["Paule Exemple", "Paule Example"],
        "aliases": ["P. Exemple"],
        "country_codes": ["FR"],
        "affiliations": [
            {
                "org_wikidata_qid": "Q987654390",
                "org_label": "Parti Exemple",
                "role": "member",
                "start": None,
                "end": None,
            }
        ],
        "known": None,
        "an_actor_ref": None,
        "reference_known": None,
    }
    assert (missing.status_code, missing.json()["in_wikidata"], missing.json()["names"]) == (
        200,
        False,
        [],
    )
    assert malformed.status_code == 422, malformed.text
    assert typed.status_code == 422, typed.text
    assert [(issue["loc"], issue["type"]) for issue in typed.json()["errors"]] == [
        (["body", "display_name"], "not_a_wikidata_label")
    ]
    assert accepted.status_code == 200, accepted.text
    person_id = accepted.json()["person_id"]
    assert (accepted.json()["status"], accepted.json()["contribution_id"]) == ("published", first)
    assert known.status_code == 409, known.text
    assert (known.json()["existing_id"], known.json()["errors"][0]["type"]) == (person_id, "known")
    assert refused.status_code == 200, refused.text
    assert (refused.json()["status"], refused.json()["person_id"]) == ("rejected", None)
    assert again.status_code == 409, again.text
    assert unknown.status_code == 404, unknown.text
    assert [each["id"] for each in found.json()["persons"]] == [person_id]
    shown = mine.json()
    assert (shown["status"], shown["person"]) == (
        "published",
        {"id": person_id, "name": "Paule Exemple"},
    )
    assert (shown["decision"]["action"], shown["decision"]["facts"]) == ("approve", FACTS)
    other = theirs.json()
    assert (other["status"], other["person"], other["decision"]["ground"]) == (
        "rejected",
        None,
        REFUSED_GROUND,
    )
    for answer in (malformed, typed, known, again, unknown):
        assert answer.headers["content-type"] == "application/problem+json"


def assert_listed(listed: httpx.Response, read: httpx.Response, ids: list[str]) -> None:
    """The proposed persons ``ids`` listed, the first one read before any decision."""
    assert listed.status_code == 200, listed.text
    page = listed.json()
    assert [each["id"] for each in page["items"]] == ids
    head = page["items"][0]
    assert head["proposed_person"] == {
        "name": "Paule Exemple",
        "public_role": ROLE,
        "source_url": PAGE,
        "wikidata_qid": QID,
    }
    assert (head["contributor_handle"], head["account_deleted"], head["known"]) == (
        SIGNED_UP,
        False,
        None,
    )
    assert page["next_cursor"] is None
    assert read.status_code == 200, read.text
    assert (read.json()["status"], read.json()["decisions"]) == ("submitted", [])


# Review of S25a: words held first because the page cuts them, and also outside quotation
# marks: the list and the preview name both reasons, and the approval asks the attestation.
async def test_the_preview_names_every_reason_the_words_were_held(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    cut = article().replace("La présidente a tranché devant", "La présidente a tranché […] devant")
    outside = await held(site, OUTSIDE, page=cut)
    await a_moderator(session_factory)

    async with api() as client:
        await as_moderator(client, mailer)
        listed = await client.get(PATH)
        preview = await client.post(f"{PATH}/{outside}/preview")

    assert listed.json()["items"][0]["held_for"] == ["elided", "outside_quotation_marks"]
    assert preview.status_code == 200, preview.text
    findings = {finding["kind"]: finding for finding in preview.json()["findings"]}
    assert findings["text_match"] == {
        "kind": "text_match",
        "result": "needs_review",
        "code": "elided",
        "also": ["outside_quotation_marks"],
    }
    assert findings["duplicate"]["also"] == []
    assert preview.json()["basis"]["needs"] == ["persons_words"]


# S25-a50 (AC1): the contributor reads the decision on their contribution, its facts and its
# ground, and that a person took it; they get it by mail too.
async def test_the_contributor_sees_the_decision_and_its_reasons(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await a_moderator(session_factory)
    async with api() as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        sent = await contributor.post(
            "/v1/contributions",
            json={
                "kind": "add_statement",
                "version": 1,
                "person_id": str(site.person.id),
                "text": PART,
                "language": "fr",
                "source": {"url": KNOWN, "kind": "press_article"},
            },
        )
        assert sent.status_code == 201, sent.text
        mine = sent.json()["id"]
        site.clock.now = datetime.now(UTC)  # the worker's clock reaches what the API took
        await site.worker(FakeFetcher({KNOWN: received(KNOWN, article())})).run_once()
        waiting = await contributor.get(f"/v1/contributions/{mine}")
        await as_moderator(moderator, mailer)
        refused = await moderator.post(f"{PATH}/{mine}/rejection", json=REJECTION)
        decided = await contributor.get(f"/v1/contributions/{mine}")

    assert waiting.json()["status"] == "awaiting_review"
    assert waiting.json()["decision"] is None
    assert refused.status_code == 200, refused.text
    shown = decided.json()
    assert shown["status"] == "rejected"
    assert shown["appeal"] is None
    decision = shown["decision"]
    assert (decision["id"], decision["action"], decision["automated"]) == (
        refused.json()["decision_id"],
        "reject",
        False,
    )
    assert (decision["facts"], decision["ground"]) == (REFUSED_FACTS, REFUSED_GROUND)
    decided_at = datetime.fromisoformat(decision["decided_at"])
    assert decision["appealable_until"] == last_day(decided_at).isoformat()
    assert decision["final"] is False
    [told] = [mail for mail in mailer.sent if mail.subject.startswith("Décision de modération")]
    assert told.to == EMAIL
    assert REFUSED_FACTS in told.body
    assert f"jusqu'au {french_day(last_day(decided_at))} inclus" in told.body


WHY = "Les mots sont dans l'article, au deuxième paragraphe : relisez la page."


async def refused_by_api(
    contributor: httpx.AsyncClient,
    moderator: httpx.AsyncClient,
    mailer: RecordingMailer,
    site: Site,
) -> str:
    """A contribution of the signed-up account, held by the worker, refused by the moderator
    (signed in on ``moderator``)."""
    sent = await contributor.post(
        "/v1/contributions",
        json={
            "kind": "add_statement",
            "version": 1,
            "person_id": str(site.person.id),
            "text": PART,
            "language": "fr",
            "source": {"url": KNOWN, "kind": "press_article"},
        },
    )
    assert sent.status_code == 201, sent.text
    mine: str = sent.json()["id"]
    site.clock.now = datetime.now(UTC)  # the worker's clock reaches what the API took
    await site.worker(FakeFetcher({KNOWN: received(KNOWN, article())})).run_once()
    refused = await moderator.post(f"{PATH}/{mine}/rejection", json=REJECTION)
    assert refused.status_code == 200, refused.text
    return mine


# S25c-c26: the contributor appeals the refusal shown on its page, once, with an explanation:
# the contribution waits for a moderator again, its refusal and the appeal shown, and can no
# longer be withdrawn. A blank explanation is refused (422), a decision other than the one in
# force or a second appeal answered in a fixed word (409), another origin and a moderator's
# account refused (403), another account's contribution unknown (404). An account that accepted
# only older CGU may appeal. What it wrote reaches neither the logs nor the audit.
async def test_a_contributor_appeals_a_refusal_once_from_its_page(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    owner_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await a_moderator(site.session_factory)
    async with api(log_level="DEBUG") as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(moderator, mailer)
        mine = await refused_by_api(contributor, moderator, mailer, site)
        shown = (await contributor.get(f"/v1/contributions/{mine}")).json()["decision"]
        with owner_engine.begin() as connection:  # the CGU changed since it accepted them
            connection.execute(text("UPDATE terms_acceptance SET version = '2026-01-01'"))
        appeal = f"/v1/contributions/{mine}/appeal"
        body = {"decision_id": shown["id"], "explanation": WHY}
        capsys.readouterr()
        blank = await contributor.post(appeal, json=body | {"explanation": " \n "})
        other = await contributor.post(appeal, json=body | {"decision_id": NOBODY})
        elsewhere = await contributor.post(
            appeal, json=body, headers={"Origin": "https://ailleurs.example"}
        )
        by_a_moderator = await moderator.post(appeal, json=body)
        unknown = await contributor.post(f"/v1/contributions/{NOBODY}/appeal", json=body)
        sent = await contributor.post(appeal, json=body)
        again = await contributor.post(appeal, json=body)
        withdrawal = await contributor.post(f"/v1/contributions/{mine}/withdrawal")
        read = await contributor.get(f"/v1/contributions/{mine}")
        logged = capsys.readouterr()

    assert blank.status_code == 422, blank.text
    assert WHY not in blank.text
    assert (other.status_code, other.json()["errors"][0]["type"]) == (409, "changed")
    assert other.json()["errors"][0]["loc"] == ["body", "decision_id"]
    assert (elsewhere.status_code, by_a_moderator.status_code) == (403, 403)
    assert unknown.status_code == 404
    assert sent.status_code == 200, sent.text
    view = sent.json()
    assert view["status"] == "awaiting_review"
    assert (view["decision"]["id"], view["decision"]["appealable_until"]) == (shown["id"], None)
    assert view["appeal"]["status"] == "open"
    assert (view["appeal"]["decision_id"], view["appeal"]["explanation"]) == (shown["id"], WHY)
    assert view["appeal"]["decided_at"] is None
    assert read.json() == view
    assert read.headers["cache-control"] == "no-store"
    assert (again.status_code, again.json()["errors"][0]["type"]) == (409, "already_appealed")
    assert withdrawal.status_code == 409
    assert (await site.contribution(UUID(mine))).status == "awaiting_review"
    events = await site.rows("SELECT action, details::text AS details FROM audit_event")
    assert WHY not in " ".join(f"{event.action} {event.details}" for event in events)
    assert ("appeal.received", f'{{"decision_id": "{shown["id"]}"}}') in [
        (event.action, event.details) for event in events
    ]
    assert WHY not in logged.out + logged.err
    assert "/v1/contributions/{contribution_id}/appeal" in logged.out  # the log was captured


APPEALS = "/v1/moderation/appeals"
HIDE_FACTS = "Les mots publiés sont ceux d'un autre orateur de la séance fictive."
HIDE_GROUND = "Règles de contribution, point 2 : les mots de la personne seulement."


async def published_by_api(contributor: httpx.AsyncClient, site: Site, said: str) -> str:
    """Words of the signed-up account the worker published: the contribution's ID."""
    sent = await contributor.post(
        "/v1/contributions",
        json={
            "kind": "add_statement",
            "version": 1,
            "person_id": str(site.person.id),
            "text": said,
            "language": "fr",
            "source": {"url": KNOWN, "kind": "press_article"},
        },
    )
    assert sent.status_code == 201, sent.text
    site.clock.now = datetime.now(UTC)  # the worker's clock reaches what the API took
    page = article(also=SECOND_SAID)
    await site.worker(FakeFetcher({KNOWN: received(KNOWN, page)})).run_once()
    assert (await site.contribution(UUID(sent.json()["id"]))).status == "published"
    contribution_id: str = sent.json()["id"]
    return contribution_id


async def hidden_and_appealed(contributor: httpx.AsyncClient, site: Site, said: str) -> str:
    """A statement of the signed-up account, hidden by the moderator from the command line, its
    hide appealed from the page of its contribution: the statement's ID."""
    mine = await published_by_api(contributor, site, said)
    statement = await site.one("SELECT id FROM statement WHERE contribution_id = :id", id=mine)
    await ModerateStatement(site.uow).run(
        StatementId(statement.id),
        ModerationActionKind.HIDE,
        facts=HIDE_FACTS,
        ground=HIDE_GROUND,
        moderator_handle=MODERATOR_HANDLE,
    )
    shown = (await contributor.get(f"/v1/contributions/{mine}")).json()["decision"]
    assert shown["action"] == "hide"
    sent = await contributor.post(
        f"/v1/contributions/{mine}/appeal", json={"decision_id": shown["id"], "explanation": WHY}
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "published"
    return str(statement.id)


# S25c-c45 (AC2): a moderator lists the open appeals of hidden statements page by page (a bad
# cursor refused), reads one with what its contributor wrote and the decisions on the
# statement, and answers it; a second answer is refused in a fixed word (409 closed). The appeal
# of a refused contribution is not on this desk (404). These routes need no registry; without
# the key of the addresses, they answer 503.
async def test_a_moderator_lists_reads_and_decides_statement_appeals(
    api: Api, mailer: RecordingMailer, site: Site, tmp_path: Path
) -> None:
    await a_moderator(site.session_factory)
    absent = tmp_path / "absent"
    async with api() as contributor, api() as reviewer, api(registry_dir=absent) as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(reviewer, mailer)
        await as_moderator(moderator, mailer)
        first = await hidden_and_appealed(contributor, site, TYPED)
        second = await hidden_and_appealed(contributor, site, SECOND_SAID)
        refused = await refused_by_api(contributor, reviewer, mailer, site)
        decision = (await contributor.get(f"/v1/contributions/{refused}")).json()["decision"]
        appealed = await contributor.post(
            f"/v1/contributions/{refused}/appeal",
            json={"decision_id": decision["id"], "explanation": WHY},
        )
        assert appealed.status_code == 200, appealed.text
        page = await moderator.get(APPEALS, params={"limit": 1})
        rest = await moderator.get(APPEALS, params={"cursor": page.json()["next_cursor"]})
        bad_cursor = await moderator.get(APPEALS, params={"cursor": "pas-un-curseur"})
        appeal_id = page.json()["items"][0]["id"]
        read = await moderator.get(f"{APPEALS}/{appeal_id}")
        [contribution_appeal] = await site.rows(
            "SELECT id FROM appeal WHERE contribution_id = :id", id=UUID(refused)
        )
        not_here = [
            await moderator.get(f"{APPEALS}/{contribution_appeal.id}"),
            await moderator.post(
                f"{APPEALS}/{contribution_appeal.id}/decision",
                json={"answer": "reverse", "facts": FACTS, "ground": GROUND},
            ),
            await moderator.get(f"{APPEALS}/{NOBODY}"),
        ]
        blank = await moderator.post(
            f"{APPEALS}/{appeal_id}/decision",
            json={"answer": "uphold", "facts": " ", "ground": GROUND},
        )
        upheld = await moderator.post(
            f"{APPEALS}/{appeal_id}/decision",
            json={"answer": "uphold", "facts": FACTS, "ground": GROUND},
        )
        again = await moderator.post(
            f"{APPEALS}/{appeal_id}/decision",
            json={"answer": "reverse", "facts": FACTS, "ground": GROUND},
        )
        closed = await moderator.get(f"{APPEALS}/{appeal_id}")
        left = await moderator.get(APPEALS)
    async with api(pii_key=None) as keyless:
        keyless.cookies.set(COOKIE, "x" * 43)
        without_key = [await keyless.request(m, p, json=b) for m, p, b in appeal_routes(appeal_id)]

    [listed] = page.json()["items"]
    assert (listed["statement"]["id"], listed["contested"]["action"]) == (first, "hide")
    assert listed["statement"]["visibility"] == "hidden_moderated"
    assert listed["statement"]["text"] == ON_THE_PAGE
    assert listed["person_name"] == site.person.display_name
    assert [item["statement"]["id"] for item in rest.json()["items"]] == [second]
    assert rest.json()["next_cursor"] is None
    assert bad_cursor.status_code == 422
    file = read.json()
    assert (file["explanation"], file["status"], file["statement"]["id"]) == (WHY, "open", first)
    assert [d["action"] for d in file["decisions"]] == ["hide"]
    assert file["decisions"][0]["facts"] == HIDE_FACTS
    assert read.headers["cache-control"] == "no-store"
    assert [answer.status_code for answer in not_here] == [404, 404, 404]
    assert blank.status_code == 422
    assert upheld.status_code == 200, upheld.text
    assert (upheld.json()["action"], upheld.json()["visibility"]) == ("uphold", "hidden_moderated")
    assert (again.status_code, again.json()["errors"][0]["type"]) == (409, "closed")
    assert (closed.json()["status"], closed.json()["outcome_id"]) == (
        "upheld",
        upheld.json()["decision_id"],
    )
    assert [item["statement"]["id"] for item in left.json()["items"]] == [second]
    assert {answer.status_code for answer in without_key} == {503}
    statement = await site.one("SELECT visibility FROM statement WHERE id = :id", id=UUID(first))
    assert statement.visibility == "hidden_moderated"


# S25c-c47 (D8): a contributor's export holds the decisions taken on its contributions and on
# the statements they published, with their facts and ground, never who took them; and its
# appeals, with what it wrote and where they stand.
async def test_the_export_holds_the_decisions_and_appeals_of_the_account(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(moderator, mailer)
        refused = await refused_by_api(contributor, moderator, mailer, site)
        hidden = await hidden_and_appealed(contributor, site, TYPED)
        exported = await contributor.post("/v1/account/export")

    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["format"] == "paroles.account-export/1"
    rejection, hide = body["decisions"]
    assert (rejection["about"], rejection["target_id"], rejection["action"]) == (
        "contribution",
        refused,
        "reject",
    )
    assert (rejection["facts"], rejection["ground"]) == (REFUSED_FACTS, REFUSED_GROUND)
    assert (hide["about"], hide["target_id"], hide["action"]) == ("statement", hidden, "hide")
    assert (hide["facts"], hide["ground"]) == (HIDE_FACTS, HIDE_GROUND)
    assert set(hide) == {"id", "about", "target_id", "action", "facts", "ground", "decided_at"}
    [appeal] = body["appeals"]
    assert (appeal["decision_id"], appeal["explanation"], appeal["status"]) == (
        hide["id"],
        WHY,
        "open",
    )
    assert set(appeal) == {
        "id",
        "decision_id",
        "contribution_id",
        "explanation",
        "status",
        "created_at",
        "decided_at",
        "outcome_id",
    }
    assert MODERATOR_HANDLE not in exported.text


# S25c-c48 (D8): a moderator's export holds what it did (each event, its target and its time),
# never the reasons it wrote, nor any detail an event of an administrator account kept.
async def test_a_moderator_export_holds_what_it_did_never_the_reasons(
    api: Api, mailer: RecordingMailer, site: Site, owner_engine: Engine
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(moderator, mailer)
        refused = await refused_by_api(contributor, moderator, mailer, site)
        await hidden_and_appealed(contributor, site, TYPED)
        [appeal] = (await moderator.get(APPEALS)).json()["items"]
        upheld = await moderator.post(
            f"{APPEALS}/{appeal['id']}/decision",
            json={"answer": "uphold", "facts": FACTS, "ground": GROUND},
        )
        assert upheld.status_code == 200, upheld.text
        with owner_engine.begin() as connection:  # an event of S15 kept its reasons
            connection.execute(
                text(
                    "INSERT INTO audit_event (id, actor_id, action, target_type, details)"
                    " SELECT gen_random_uuid(), id, 'report.rejected', 'report',"
                    " jsonb_build_object('facts', CAST(:facts AS text))"
                    " FROM app_user WHERE handle = :handle"
                ),
                {"facts": REFUSED_FACTS, "handle": MODERATOR_HANDLE},
            )
        exported = await moderator.post("/v1/account/export")

    assert exported.status_code == 200, exported.text
    body = exported.json()
    actions = [event["action"] for event in body["audit"]]
    assert "moderation.uphold" in actions
    assert "report.rejected" in actions
    assert {str(event["target_id"]) for event in body["audit"]} >= {refused}
    assert all(event["details"] == {} for event in body["audit"])
    assert (body["decisions"], body["appeals"], body["contributions"]) == ([], [], [])
    for reason in (FACTS, GROUND, REFUSED_FACTS, REFUSED_GROUND, HIDE_FACTS, HIDE_GROUND, WHY):
        assert reason not in exported.text


# S25c-c27: an item an appeal reopened is flagged in its list (a held contribution, a proposed
# person), and its page shows the appeal: the decision it contests, when, and what its
# contributor wrote. An item never refused is not flagged.
async def test_an_appealed_item_is_flagged_and_shows_the_appeal_to_the_moderator(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    never_refused = await held(site, OUTSIDE)
    async with api() as contributor, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(moderator, mailer)
        mine = await refused_by_api(contributor, moderator, mailer, site)
        proposed = (await contributor.post("/v1/persons", json=PROPOSED)).json()["id"]
        assert (
            await moderator.post(f"{PERSONS}/{proposed}/rejection", json=REJECTION)
        ).status_code == 200
        for path in (f"/v1/contributions/{mine}", f"/v1/contributions/{proposed}"):
            decision = (await contributor.get(path)).json()["decision"]["id"]
            sent = await contributor.post(
                f"{path}/appeal", json={"decision_id": decision, "explanation": WHY}
            )
            assert sent.status_code == 200, sent.text
        listed = await moderator.get(PATH)
        read = await moderator.get(f"{PATH}/{mine}")
        persons = await moderator.get(PERSONS)
        person = await moderator.get(f"{PERSONS}/{proposed}")

    assert {item["id"]: item["appealed"] for item in listed.json()["items"]} == {
        str(never_refused): False,
        mine: True,
    }
    [refusal] = [d for d in read.json()["decisions"] if d["action"] == "reject"]
    appeal = read.json()["appeal"]
    assert (appeal["decision_id"], appeal["explanation"]) == (refusal["id"], WHY)
    assert appeal["created_at"] is not None
    assert [(item["id"], item["appealed"], item["appeal"]) for item in persons.json()["items"]] == [
        (proposed, True, None)
    ]
    assert person.json()["appeal"]["explanation"] == WHY
    assert person.json()["status"] == "submitted"
    assert read.headers["cache-control"] == "no-store"


# S25-a44: only a moderator's session reaches the routes of moderation: none, 401; a person's
# account, or a moderator's demoted since it signed in, 403.
async def test_moderation_routes_need_a_moderator_session(
    api: Api,
    mailer: RecordingMailer,
    session_factory: async_sessionmaker[AsyncSession],
    owner_engine: Engine,
) -> None:
    await a_moderator(session_factory)
    every = (
        routes(NOBODY)
        + person_routes(NOBODY)
        + appeal_routes(NOBODY)
        + report_routes(NOBODY)
        + feedback_routes(NOBODY)
        + batch_routes(NOBODY)
        + import_routes(NOBODY)
        + [("GET", QUEUE, None)]
    )
    async with api() as client:
        anonymous = [await client.request(m, p, json=b) for m, p, b in every]
        client.cookies.set(COOKIE, "x" * 43)
        unknown = [await client.request(m, p, json=b) for m, p, b in every]
    async with api() as client:
        await signed_up(client, mailer, handle=SIGNED_UP)
        person = [await client.request(m, p, json=b) for m, p, b in every]
    async with api() as client:
        await as_moderator(client, mailer)
        with owner_engine.begin() as connection:
            connection.execute(
                text("UPDATE app_user SET roles = '{}' WHERE handle = :handle"),
                {"handle": MODERATOR_HANDLE},
            )
        demoted = [await client.request(m, p, json=b) for m, p, b in every]

    assert {answer.status_code for answer in anonymous + unknown} == {401}
    assert {answer.status_code for answer in person + demoted} == {403}
    for answer in anonymous + unknown + person + demoted:
        assert answer.headers["content-type"] == "application/problem+json"


# S25-a45 (CSRF): a page of another site, or a request without an Origin, decides nothing, even
# with a moderator's session.
@pytest.mark.parametrize("origin", ["http://elsewhere.example", "null", None])
async def test_unsafe_moderation_routes_refuse_another_origin_even_for_a_moderator(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
    origin: str | None,
) -> None:
    part = await held(site, PART)
    proposed = await a_proposed_person(api, mailer)
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        if origin is None:
            del client.headers["Origin"]
        else:
            client.headers["Origin"] = origin
        answers = [await client.post(p, json=b) for m, p, b in routes(str(part)) if m == "POST"]
        answers += [
            await client.post(p, json=b) for m, p, b in person_routes(proposed) if m == "POST"
        ]
        answers += [
            await client.post(p, json=b) for m, p, b in appeal_routes(NOBODY) if m == "POST"
        ]
        answers += [
            await client.post(p, json=b) for m, p, b in report_routes(NOBODY) if m == "POST"
        ]
        answers += [
            await client.post(p, json=b) for m, p, b in feedback_routes(NOBODY) if m == "POST"
        ]
        answers += [await client.post(p, json=b) for m, p, b in batch_routes(NOBODY) if m == "POST"]
        answers += [
            await client.post(p, json=b) for m, p, b in import_routes(NOBODY) if m == "POST"
        ]

    assert {answer.status_code for answer in answers} == {403}
    assert (await site.contribution(part)).status == "awaiting_review"
    assert (await site.contribution(ContributionId(UUID(proposed)))).status == "submitted"
    assert await site.rows("SELECT id FROM moderation_action") == []
    assert await site.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=QID) == []


# S25-a46: an answer of moderation, or a refusal, is kept by no cache and indexed by no engine.
async def test_moderation_answers_and_errors_are_never_stored_nor_indexed(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    part = await held(site, PART)
    proposed = await a_proposed_person(api, mailer)
    await a_moderator(session_factory)
    async with api() as client:
        anonymous = await client.get(PATH)
        await as_moderator(client, mailer)
        answers = [
            anonymous,
            await client.get(PATH),
            await client.get(f"{PATH}/{part}"),
            await client.post(f"{PATH}/{part}/preview"),
            await client.get(f"{PATH}/{NOBODY}"),
            await client.post(f"{PATH}/{part}/rejection", json=REJECTION),
            await client.post(f"{PATH}/{part}/rejection", json=REJECTION),
            await client.get(PERSONS),
            await client.get(f"{PERSONS}/{proposed}"),
            await client.post(f"{PERSONS}/{proposed}/preview", json={"wikidata_qid": QID}),
            await client.post(f"{PERSONS}/{NOBODY}/rejection", json=REJECTION),
            await client.post(f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE),
            await client.post(f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE),
            await client.get(BATCHES),
            await client.get(f"{BATCHES}/{NOBODY}"),
            await client.post(f"{BATCHES}/{NOBODY}/refusal", json=REJECTION),
            await client.get(IMPORTS),
            await client.get(f"{IMPORTS}/{NOBODY}"),
            await client.post(f"{IMPORTS}/{NOBODY}/rejection", json=REJECTION),
        ]

    assert [answer.status_code for answer in answers] == [
        *(401, 200, 200, 200, 404, 200, 409),
        *(200, 200, 200, 404, 200, 409),
        *(200, 404, 404),
        *(200, 404, 404),
    ]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["x-robots-tag"] == "noindex"


# S25-a47: the held contributions come page by page, oldest first, from a cursor the server
# wrote; another is refused.
async def test_the_list_pages_by_cursor_in_a_stable_order_and_refuses_a_bad_cursor(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = [await held(site, said) for said in (PART, OUTSIDE, PART + " Encore.")]
    await a_moderator(session_factory)
    async with api() as client:
        await as_moderator(client, mailer)
        first = (await client.get(PATH, params={"limit": 2})).json()
        second = (
            await client.get(PATH, params={"limit": 2, "cursor": first["next_cursor"]})
        ).json()
        bad = await client.get(PATH, params={"cursor": "pas-un-curseur"})

    assert [each["id"] for each in first["items"]] == [str(ids[0]), str(ids[1])]
    assert [each["id"] for each in second["items"]] == [str(ids[2])]
    assert second["next_cursor"] is None
    assert bad.status_code == 422, bad.text


# S25-a48: an app whose registry of publishers cannot be read still starts; its moderation
# answers 503 while the rest of the session works.
async def test_moderation_answers_503_without_the_registry_and_the_api_still_starts(
    api: Api,
    mailer: RecordingMailer,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    await a_moderator(session_factory)
    async with api(registry_dir=tmp_path / "absent") as client:
        health = await client.get("/healthz")
        await as_moderator(client, mailer)
        account = await client.get("/v1/account")
        answers = [await client.request(m, p, json=b) for m, p, b in routes(NOBODY)]

    assert (health.status_code, account.status_code) == (200, 200)
    assert {answer.status_code for answer in answers} == {503}


# S25-b11: the decisions on proposed persons need no registry nor copies, only Wikidata and the
# key of the addresses. Wikidata out of reach, a preview or an acceptance answers 503 and
# nothing is written; without the key, the routes of proposed persons answer 503.
async def test_person_routes_answer_503_while_wikidata_or_the_key_is_missing(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    proposed = await a_proposed_person(api, mailer)
    await a_moderator(session_factory)
    down = FakeDirectory(error=DirectoryError("Wikidata could not be reached"))
    async with api(directory=down) as client:
        await as_moderator(client, mailer)
        listed = await client.get(PERSONS)
        unreachable = [
            await client.post(f"{PERSONS}/{proposed}/preview", json={"wikidata_qid": QID}),
            await client.post(f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE),
        ]
    async with api(pii_key=None) as client:
        client.cookies.set(COOKIE, "x" * 43)
        keyless = [await client.request(m, p, json=b) for m, p, b in person_routes(proposed)]

    assert listed.status_code == 200, listed.text
    assert {answer.status_code for answer in unreachable} == {503}
    assert all(answer.headers["cache-control"] == "no-store" for answer in unreachable)
    assert {answer.status_code for answer in keyless} == {503}
    assert (await site.contribution(ContributionId(UUID(proposed)))).status == "submitted"
    assert await site.rows("SELECT id FROM person WHERE wikidata_qid = :qid", qid=QID) == []
    assert await site.rows("SELECT id FROM moderation_action") == []


# Review of S25b: an item whose Assembly reference is already another person's is answered
# with a fixed word at the item's field and that person's ID, never a bare conflict that a
# form would take for a changed proposal.
async def test_an_assembly_reference_held_by_another_person_is_answered_with_that_person(
    api: Api, mailer: RecordingMailer, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await a_moderator(session_factory)
    holder = Person(
        id=PersonId(uuid7()),
        display_name="Dominique Exemple",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=OTHER_QID,
        status=PersonStatus.ACTIVE,
        an_actor_ref=AN_REF,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        await uow.persons.add(holder, ChangeContext(author_id=registry.id, reason="test"))
        await uow.commit()
    proposed = await a_proposed_person(api, mailer)
    directory = FakeDirectory(item(an_actor_refs=(AN_REF,)), item(OTHER_QID))
    async with api(directory) as moderator:
        await as_moderator(moderator, mailer)
        preview = await moderator.post(f"{PERSONS}/{proposed}/preview", json={"wikidata_qid": QID})
        changed = await moderator.post(f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE)
        taken = await moderator.post(
            f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE | {"an_actor_ref": AN_REF}
        )
        read = await moderator.get(f"{PERSONS}/{proposed}")

    # The reference an acceptance would keep is shown before it, with the person who holds it.
    assert preview.json()["an_actor_ref"] == AN_REF
    assert preview.json()["reference_known"] == {"id": str(holder.id), "name": "Dominique Exemple"}
    # An acceptance of another reference than the one read (here: none) is refused, not written.
    assert changed.status_code == 409, changed.text
    assert [(issue["loc"], issue["type"]) for issue in changed.json()["errors"]] == [
        (["body", "an_actor_ref"], "item_changed")
    ]
    assert taken.status_code == 409, taken.text
    assert taken.headers["content-type"] == "application/problem+json"
    assert [(issue["loc"], issue["type"]) for issue in taken.json()["errors"]] == [
        (["body", "wikidata_qid"], "an_reference_taken")
    ]
    assert taken.json()["existing_id"] == str(holder.id)
    assert read.json()["status"] == "submitted"


async def a_proposed_person(api: Api, mailer: RecordingMailer) -> str:
    """A person proposed by an account signed up on the site; its contribution's ID."""
    async with api() as client:
        await signed_up(client, mailer, handle=SIGNED_UP)
        proposed = await client.post("/v1/persons", json=PROPOSED)
    assert proposed.status_code == 201, proposed.text
    return str(proposed.json()["id"])


# S25-a49, a51: a moderator's session leaves its decisions in the log by their IDs (web as on
# the command line), and no address, token nor handle in the log, the audit or an error.
async def test_no_personal_data_reaches_the_logs_or_the_audit_of_a_moderation_session(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    session_factory: async_sessionmaker[AsyncSession],
    capsys: pytest.CaptureFixture[str],
) -> None:
    part = await held(site, PART)
    proposed = await a_proposed_person(api, mailer)
    await a_moderator(session_factory)
    capsys.readouterr()
    answers: list[httpx.Response] = []

    async def keep(response: httpx.Response) -> None:
        await response.aread()
        answers.append(response)

    async with api(log_level="DEBUG") as client:
        client.event_hooks["response"] = [keep]
        token = await as_moderator(client, mailer)
        cookie = client.cookies.get(COOKIE)
        await client.get(PATH)
        await client.get(f"{PATH}/{NOBODY}")
        await client.post(f"{PATH}/{part}/preview")
        await client.post(f"{PATH}/{part}/approval", json=APPROVAL | {"expected_text": PART})
        await client.post(f"{PATH}/{part}/approval", json=APPROVAL)
        await client.get(PERSONS)
        await client.post(f"{PERSONS}/{proposed}/preview", json={"wikidata_qid": QID})
        await client.post(
            f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE | {"display_name": "Paule Ex."}
        )
        await client.post(f"{PERSONS}/{proposed}/acceptance", json=ACCEPTANCE)
        # S25c: the reports desk, where the moderator reads who reported and what they wrote.
        published = await statement_of(site, str(part))
        async with api(log_level="DEBUG") as public:  # one log configuration for both apps
            rejected = await reported_by_api(public, published, named=True)
            acted_on = await reported_by_api(public, published, "private_person", named=True)
        await client.get(REPORTS)
        await client.post(f"{REPORTS}/{rejected}/reading")
        await client.post(
            f"{REPORTS}/{rejected}/rejection", json=REJECTION | {"facts": NOTIFIER_NAME}
        )
        await client.post(f"{REPORTS}/{rejected}/rejection", json=REJECTION)
        await client.post(f"{REPORTS}/{acted_on}/reading")
        await client.post(f"{REPORTS}/{acted_on}/action", json={"action": "hide"} | REJECTION)
        structlog.get_logger("probe").debug("probe_line")
    logged = capsys.readouterr()

    secret = [
        value.lower()
        for value in (
            MODERATOR_EMAIL,
            "moderation-temoin",
            MODERATOR_HANDLE,
            HANDLE,
            SIGNED_UP,
            token,
            NOTIFIER_NAME,
            NOTIFIER_EMAIL,
            NOTICE,
        )
    ]
    assert cookie is not None
    secret.append(cookie.lower())
    events = await site.rows("SELECT action, details::text AS details FROM audit_event")
    where = {
        "log": (logged.out + logged.err).lower(),
        "audit": " ".join(f"{event.action} {event.details}" for event in events).lower(),
        "errors": " ".join(a.text for a in answers if a.status_code >= 400).lower(),
    }
    leaks = [
        (place, value[:12]) for place, said in where.items() for value in secret if value in said
    ]
    assert leaks == []
    assert "probe_line" in where["log"]
    assert "moderation_decided" in where["log"]
    assert str(part) in where["log"]
    assert proposed in where["log"]
    # A decision taken on the reports desk leaves its line by its IDs, as on the command line
    # (docs/ops/restore.md redoes them from it).
    decided = [
        json.loads(line)
        for line in (logged.out + logged.err).splitlines()
        if '"moderation_decided"' in line
    ]
    assert {
        (line["action"], line.get("statement_id"), line.get("report_id"))
        for line in decided
        if line.get("report_id") in (rejected, acted_on)
    } == {("reject", None, rejected), ("hide", published, acted_on)}
    assert any(answer.status_code >= 400 for answer in answers)


REPORTS = "/v1/moderation/reports"
NOTIFIER_NAME = "Sacha Exemple"
NOTIFIER_EMAIL = "sacha-signale@example.org"
NOTICE = "Explication inventée : ces mots seraient ceux d'un autre orateur de la séance fictive."


async def statement_of(site: Site, contribution_id: str) -> str:
    found = await site.one(
        "SELECT id FROM statement WHERE contribution_id = :id", id=contribution_id
    )
    return str(found.id)


async def reported_by_api(
    client: httpx.AsyncClient, statement_id: str, category: str = "defamation", *, named: bool
) -> str:
    """A notice about the statement, sent from its page: its reference."""
    body: dict[str, Any] = {
        "target_type": "statement",
        "target_id": statement_id,
        "category": category,
        "explanation": NOTICE,
        "good_faith": True,
    }
    if named:
        body |= {"reporter_name": NOTIFIER_NAME, "reporter_email": NOTIFIER_EMAIL}
    sent = await client.post("/v1/reports", json=body)
    assert sent.status_code == 201, sent.text
    reference: str = sent.json()["reference"]
    return reference


def report_routes(report_id: str) -> list[tuple[str, str, Any]]:
    item = f"{REPORTS}/{report_id}"
    return [
        ("GET", REPORTS, None),
        ("POST", f"{item}/reading", None),
        ("POST", f"{item}/action", {"action": "hide", "facts": FACTS, "ground": GROUND}),
        ("POST", f"{item}/rejection", REJECTION),
    ]


# S25c-c49: the open reports wait on their own desk, the priority categories first, then the
# oldest, page by page from a cursor the server wrote; a closed one is not there. A list shows
# what is reported and why in one word, never who sent it, their address nor what they wrote.
# The desk needs no registry.
async def test_open_reports_are_listed_by_priority_without_sender_nor_explanation(
    api: Api, mailer: RecordingMailer, site: Site, tmp_path: Path
) -> None:
    await a_moderator(site.session_factory)
    async with (
        api() as contributor,
        api() as public,
        api(registry_dir=tmp_path / "no") as moderator,
    ):
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        first = await statement_of(site, await published_by_api(contributor, site, TYPED))
        second = await statement_of(site, await published_by_api(contributor, site, SECOND_SAID))
        defamation = await reported_by_api(public, first, named=True)
        attribution = await reported_by_api(public, second, "wrong_attribution", named=False)
        context = await reported_by_api(public, first, "out_of_context", named=False)
        rejected = await reported_by_api(public, second, "other", named=False)
        await RejectReport(site.uow, cipher=FernetCipher(PII_KEY)).run(
            ReportId(UUID(rejected)), facts=FACTS, ground=GROUND, moderator_handle=MODERATOR_HANDLE
        )
        await as_moderator(moderator, mailer)
        page = await moderator.get(REPORTS, params={"limit": 2})
        rest = await moderator.get(REPORTS, params={"cursor": page.json()["next_cursor"]})
        bad_cursor = await moderator.get(REPORTS, params={"cursor": "pas-un-curseur"})
    async with api(pii_key=None) as keyless:
        keyless.cookies.set(COOKIE, "x" * 43)
        without_key = [await keyless.request(m, p, json=b) for m, p, b in report_routes(context)]

    assert page.status_code == 200, page.text
    assert [item["id"] for item in page.json()["items"]] == [attribution, context]
    assert [item["id"] for item in rest.json()["items"]] == [defamation]
    assert rest.json()["next_cursor"] is None
    assert bad_cursor.status_code == 422
    [listed] = rest.json()["items"]
    assert listed == {
        "id": defamation,
        "created_at": listed["created_at"],
        "category": "defamation",
        "priority": False,
        "status": "acknowledged",
        "target_type": "statement",
        "statement": {
            "id": first,
            "text": ON_THE_PAGE,
            "language": "fr",
            "visibility": "public",
        },
        "person_name": site.person.display_name,
    }
    assert page.json()["items"][0]["priority"] is True
    said = (page.text + rest.text).casefold()
    for private in (NOTIFIER_NAME, NOTIFIER_EMAIL, NOTICE):
        assert private.casefold() not in said
    assert page.headers["cache-control"] == "no-store"
    assert {answer.status_code for answer in without_key} == {503}


# S25c-c50: a moderator reads one report at a time, by a POST from the site: what its sender
# wrote and their name, whether they left an address (never the address: the site mails the
# decision itself), the statement with the decisions on it and the other open reports about it.
# The report is now in review; each reading is recorded in the audit log with who read, never
# what was read.
async def test_reading_a_report_shows_its_sender_once_audited_by_post_and_never_the_address(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as public, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        statement_id = await statement_of(site, await published_by_api(contributor, site, TYPED))
        named = await reported_by_api(public, statement_id, named=True)
        other = await reported_by_api(public, statement_id, "out_of_context", named=False)
        await as_moderator(moderator, mailer)
        by_get = await moderator.get(f"{REPORTS}/{named}/reading")
        read = await moderator.post(f"{REPORTS}/{named}/reading")
        again = await moderator.post(f"{REPORTS}/{named}/reading")
        missing = await moderator.post(f"{REPORTS}/{NOBODY}/reading")
        listed = await moderator.get(REPORTS)

    assert by_get.status_code == 405
    assert read.status_code == 200, read.text
    file = read.json()
    assert file == {
        "id": named,
        "created_at": file["created_at"],
        "category": "defamation",
        "priority": False,
        "status": "in_review",
        "target_type": "statement",
        "explanation": NOTICE,
        "reporter_name": NOTIFIER_NAME,
        "has_address": True,
        "email_unreadable": False,
        "decided_at": None,
        "decision_id": None,
        "statement": {
            "id": statement_id,
            "text": ON_THE_PAGE,
            "language": "fr",
            "visibility": "public",
        },
        "passage_text": None,
        "person_name": site.person.display_name,
        "decisions": [],
        "other_reports": [
            {
                "id": other,
                "created_at": file["other_reports"][0]["created_at"],
                "category": "out_of_context",
                "status": "received",  # no address: no acknowledgment
            }
        ],
    }
    assert NOTIFIER_EMAIL not in read.text
    assert read.headers["cache-control"] == "no-store"
    assert again.status_code == 200
    assert missing.status_code == 404
    assert {item["id"]: item["status"] for item in listed.json()["items"]}[named] == "in_review"
    moderator_id = (
        await site.one("SELECT id FROM app_user WHERE handle = :h", h=MODERATOR_HANDLE)
    ).id
    readings = await site.rows(
        "SELECT actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action = 'report.identity_read' ORDER BY created_at"
    )
    assert [(r.actor_id, r.target_type, str(r.target_id), r.details) for r in readings] == [
        (moderator_id, "report", named, {}),
        (moderator_id, "report", named, {}),
    ]


# Review of S25c-2: a notice about one passage (the result page reports passages) is read with
# the words of that passage next to its statement.
async def test_reading_a_passage_report_shows_the_passage_it_names(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as public, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        statement_id = await statement_of(site, await published_by_api(contributor, site, TYPED))
        passage = await site.one(
            "SELECT id, text FROM passage WHERE statement_id = CAST(:s AS uuid) ORDER BY ordinal"
            " LIMIT 1",
            s=statement_id,
        )
        sent = await public.post(
            "/v1/reports",
            json={
                "target_type": "passage",
                "target_id": str(passage.id),
                "category": "out_of_context",
                "explanation": NOTICE,
                "good_faith": True,
            },
        )
        assert sent.status_code == 201, sent.text
        await as_moderator(moderator, mailer)
        read = await moderator.post(f"{REPORTS}/{sent.json()['reference']}/reading")

    assert read.status_code == 200, read.text
    file = read.json()
    assert file["target_type"] == "passage"
    assert file["statement"]["id"] == statement_id
    assert file["passage_text"] == passage.text


# S25c-c51 (AC1): a moderator who read a report hides its statement from the site, with both
# reasons: the decision closes this report and every other open one about the statement, the
# contributor is told it followed a notice, and the notifier who left an address gets the
# decision and its ground, never its facts. Only a hide or a legal removal answers a report;
# reasons that name the notifier are refused; a second decision finds the report closed.
async def test_a_report_decided_on_the_site_hides_its_statement_and_tells_both_sides(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as public, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        mine = await published_by_api(contributor, site, TYPED)
        statement_id = await statement_of(site, mine)
        named = await reported_by_api(public, statement_id, named=True)
        other = await reported_by_api(public, statement_id, "out_of_context", named=False)
        await as_moderator(moderator, mailer)
        await moderator.post(f"{REPORTS}/{named}/reading")
        action = f"{REPORTS}/{named}/action"
        restore = await moderator.post(action, json={"action": "restore"} | REJECTION)
        naming = await moderator.post(
            action, json={"action": "hide", "facts": f"Selon {NOTIFIER_NAME}.", "ground": GROUND}
        )
        before = len(mailer.sent)
        hidden = await moderator.post(action, json={"action": "hide"} | REJECTION)
        again = await moderator.post(action, json={"action": "remove_legal"} | REJECTION)
        shown = await contributor.get(f"/v1/contributions/{mine}")

    assert restore.status_code == 422
    assert (naming.status_code, naming.json()["errors"][0]["type"]) == (422, "names_a_notifier")
    assert hidden.status_code == 200, hidden.text
    decided = hidden.json()
    assert (decided["report_id"], decided["action"], decided["visibility"]) == (
        named,
        "hide",
        "hidden_moderated",
    )
    assert (again.status_code, again.json()["errors"][0]["type"]) == (409, "closed")
    statement = await site.one(
        "SELECT visibility FROM statement WHERE id = :id", id=UUID(statement_id)
    )
    assert statement.visibility == "hidden_moderated"
    closed = await site.rows(
        "SELECT id, status, decision_id FROM report WHERE id IN (:a, :b) ORDER BY id",
        a=UUID(named),
        b=UUID(other),
    )
    assert {(str(r.id), r.status, str(r.decision_id)) for r in closed} == {
        (named, "actioned", decided["decision_id"]),
        (other, "actioned", decided["decision_id"]),
    }
    told = mailer.sent[before:]
    [to_contributor] = [mail for mail in told if mail.to == EMAIL]
    [to_notifier] = [mail for mail in told if mail.to == NOTIFIER_EMAIL]
    assert "Elle fait suite à un signalement." in to_contributor.body
    assert REFUSED_FACTS in to_contributor.body
    assert to_notifier.subject == f"Suite donnée à votre signalement (référence {named})"
    assert REFUSED_GROUND in to_notifier.body
    assert REFUSED_FACTS not in to_notifier.body
    assert shown.json()["decision"]["action"] == "hide"


# S25c-c52 (AC1): a moderator rejects a report from the site with both reasons: a decision on
# the report (its facts never leave the moderation), the statement stays public and its
# contributor is not told; the notifier who left an address gets the decision, its ground and
# the link to the statement, which stays visible. A closed report is decided no more.
async def test_a_report_rejected_on_the_site_is_a_decision_told_to_its_notifier(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as public, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        statement_id = await statement_of(site, await published_by_api(contributor, site, TYPED))
        named = await reported_by_api(public, statement_id, named=True)
        await as_moderator(moderator, mailer)
        rejection = f"{REPORTS}/{named}/rejection"
        naming = await moderator.post(
            rejection, json={"facts": FACTS, "ground": f"Écrit à {NOTIFIER_EMAIL}."}
        )
        before = len(mailer.sent)
        rejected = await moderator.post(rejection, json=REJECTION)
        again = await moderator.post(rejection, json=REJECTION)
        hide = await moderator.post(
            f"{REPORTS}/{named}/action", json={"action": "hide"} | REJECTION
        )
        missing = await moderator.post(f"{REPORTS}/{NOBODY}/rejection", json=REJECTION)

    assert (naming.status_code, naming.json()["errors"][0]["type"]) == (422, "names_a_notifier")
    assert rejected.status_code == 200, rejected.text
    decided = rejected.json()
    assert (decided["report_id"], decided["action"], decided["visibility"]) == (
        named,
        "reject_report",
        None,
    )
    assert [(a.status_code, a.json()["errors"][0]["type"]) for a in (again, hide)] == [
        (409, "closed"),
        (409, "closed"),
    ]
    assert missing.status_code == 404
    report = await site.one("SELECT status, decision_id FROM report WHERE id = :id", id=named)
    assert (report.status, str(report.decision_id)) == ("rejected", decided["decision_id"])
    action = await site.one(
        "SELECT target_type, target_id, decided_by FROM moderation_action WHERE id = :id",
        id=decided["decision_id"],
    )
    assert (action.target_type, str(action.target_id)) == ("report", named)
    statement = await site.one(
        "SELECT visibility FROM statement WHERE id = :id", id=UUID(statement_id)
    )
    assert statement.visibility == "public"
    told = mailer.sent[before:]
    assert [mail.to for mail in told] == [NOTIFIER_EMAIL]
    [to_notifier] = told
    assert to_notifier.subject == f"Suite donnée à votre signalement (référence {named})"
    assert REFUSED_GROUND in to_notifier.body
    assert REFUSED_FACTS not in to_notifier.body
    assert "Il reste visible sur le site" in to_notifier.body
    assert f"/parole/{statement_id}" in to_notifier.body


FEEDBACK = "/v1/moderation/feedback"
# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
READER_COMMENT = "Commentaire temoin : ce passage parle d'un autre sujet."


def feedback_routes(feedback_id: str) -> list[tuple[str, str, Any]]:
    return [
        ("GET", FEEDBACK, None),
        ("POST", f"{FEEDBACK}/{feedback_id}/review", {"outcome": "kept"}),
    ]


# S25c-c56 (Q11): a moderator reviews each feedback once, from the site: kept for the
# evaluation, or dismissed, which erases its comment at once; the kept ones and the dismissed
# ones are listed on demand. Each review is in the audit log with its outcome, never the
# comment, nor is the comment ever logged. The desk needs no registry.
async def test_feedback_is_reviewed_once_a_dismissed_comment_erased_kept_ones_listed(
    api: Api,
    mailer: RecordingMailer,
    site: Site,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await published_by_api(contributor, site, TYPED)
        await published_by_api(contributor, site, SECOND_SAID)
    first, second = await passages(site.session_factory)
    kept = await feedback_on(
        site.session_factory,
        first,
        age="2 hours",
        suggested="contradicts",
        comment=READER_COMMENT,
        stored=None,
    )
    dismissed = await feedback_on(
        site.session_factory,
        second,
        age="1 hour",
        suggested="nuanced",
        comment=READER_COMMENT,
        stored=None,
    )
    capsys.readouterr()
    async with api(registry_dir=tmp_path / "no", log_level="DEBUG") as moderator:
        await as_moderator(moderator, mailer)
        waiting = await moderator.get(FEEDBACK)
        keep = await moderator.post(f"{FEEDBACK}/{kept}/review", json={"outcome": "kept"})
        again = await moderator.post(f"{FEEDBACK}/{kept}/review", json={"outcome": "dismissed"})
        dismiss = await moderator.post(
            f"{FEEDBACK}/{dismissed}/review", json={"outcome": "dismissed"}
        )
        gone = await moderator.post(f"{FEEDBACK}/{NOBODY}/review", json={"outcome": "kept"})
        unknown = await moderator.post(f"{FEEDBACK}/{kept}/review", json={"outcome": "maybe"})
        left = await moderator.get(FEEDBACK)
        kept_ones = await moderator.get(FEEDBACK, params={"outcome": "kept"})
        dismissed_ones = await moderator.get(FEEDBACK, params={"outcome": "dismissed"})
    logged = capsys.readouterr().out
    async with api(pii_key=None) as keyless:
        keyless.cookies.set(COOKIE, "x" * 43)
        without_key = [
            await keyless.request(m, p, json=b) for m, p, b in feedback_routes(str(kept))
        ]

    assert waiting.status_code == 200, waiting.text
    assert [item["id"] for item in waiting.json()["items"]] == [str(kept), str(dismissed)]
    listed = waiting.json()["items"][0]
    assert listed == {
        "id": str(kept),
        "created_at": listed["created_at"],
        "shown": "supports",
        "method": {
            "engine": "nli",
            "engine_version": "nli-fictif@1",
            "prompt_version": "nli.md@abc123",
        },
        "suggested": "contradicts",
        "comment": READER_COMMENT,
        "passage": {
            "id": str(first.id),
            "text": first.text,
            "language": "fr",
            "visibility": "public",
            "statement_id": str(first.statement_id),
        },
        "person_name": site.person.display_name,
        "hypothesis": None,
        "review": None,
    }
    assert keep.status_code == 200, keep.text
    assert keep.json() == {
        "feedback_id": str(kept),
        "outcome": "kept",
        "reviewed_at": keep.json()["reviewed_at"],
    }
    assert (again.status_code, again.json()["errors"][0]["type"]) == (409, "reviewed")
    assert dismiss.status_code == 200, dismiss.text
    assert gone.status_code == 404
    assert unknown.status_code == 422
    assert left.json() == {"items": [], "next_cursor": None}
    [one] = kept_ones.json()["items"]
    assert (one["id"], one["comment"]) == (str(kept), READER_COMMENT)
    assert one["review"] == {"outcome": "kept", "reviewed_at": keep.json()["reviewed_at"]}
    [other] = dismissed_ones.json()["items"]
    assert (other["id"], other["comment"], other["review"]["outcome"]) == (
        str(dismissed),
        None,
        "dismissed",
    )
    stored = await site.rows("SELECT id, comment FROM stance_feedback ORDER BY created_at")
    assert [(row.id, row.comment) for row in stored] == [(kept, READER_COMMENT), (dismissed, None)]
    events = await site.rows(
        "SELECT action, target_type, target_id, details FROM audit_event"
        " WHERE action LIKE 'feedback.%' ORDER BY id"
    )
    assert [(e.action, e.target_type, e.target_id, e.details) for e in events] == [
        ("feedback.reviewed", "stance_feedback", kept, {"outcome": "kept"}),
        ("feedback.reviewed", "stance_feedback", dismissed, {"outcome": "dismissed"}),
        ("feedback.comment_erased", "stance_feedback", dismissed, {}),
    ]
    assert f"{FEEDBACK}/{{feedback_id}}/review" in logged  # the route, never its IDs
    assert READER_COMMENT.casefold() not in logged.casefold()
    assert waiting.headers["cache-control"] == "no-store"
    assert {answer.status_code for answer in without_key} == {503}


QUEUE = "/v1/moderation/queue"
REPLY = {
    "requester_name": "Alex Exemple",
    "requester_capacity": "representative",
    "requester_email": "alex-reponse@example.org",
    "text": "Réponse inventée : la personne fictive précise sa pensée sur ce point.",
}


# S25c-c58 (Q7, D7): the front page of the desk counts what waits in each section: the held
# contributions, the proposed persons, the appeals of hidden statements, the open reports and
# the priority ones among them, the feedback to review, the held items of the imports and the
# requests for a right of reply. Counts only, never a word, a name nor an address; it needs
# neither the registry nor Wikidata.
async def test_the_queue_counts_each_section_without_personal_data_even_without_the_registry(
    api: Api, mailer: RecordingMailer, site: Site, tmp_path: Path
) -> None:
    await a_moderator(site.session_factory)
    await held(site, PART)
    async with api() as contributor, api() as public:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        proposed = await contributor.post("/v1/persons", json=PROPOSED)
        assert proposed.status_code == 201, proposed.text
        reported = await statement_of(site, await published_by_api(contributor, site, TYPED))
        await hidden_and_appealed(contributor, site, SECOND_SAID)
        await reported_by_api(public, reported, named=True)
        await reported_by_api(public, reported, "wrong_attribution", named=False)
        replied = await public.post("/v1/replies", json=REPLY | {"statement_id": reported})
        assert replied.status_code == 201, replied.text
    first, second = await passages(site.session_factory)
    for passage in (first, second):
        await feedback_on(
            site.session_factory,
            passage,
            age="1 hour",
            suggested="contradicts",
            comment=READER_COMMENT,
            stored=None,
        )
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
    down = FakeDirectory(error=DirectoryError("Wikidata could not be reached"))
    async with api(registry_dir=tmp_path / "no", directory=down) as moderator:
        anonymous = await moderator.get(QUEUE)
        await as_moderator(moderator, mailer)
        reviewed = await moderator.get(FEEDBACK)
        await moderator.post(
            f"{FEEDBACK}/{reviewed.json()['items'][0]['id']}/review", json={"outcome": "kept"}
        )
        counted = await moderator.get(QUEUE)
    async with api(pii_key=None) as keyless:
        keyless.cookies.set(COOKIE, "x" * 43)
        without_key = await keyless.get(QUEUE)

    assert anonymous.status_code == 401
    assert counted.status_code == 200, counted.text
    assert counted.json() == {
        "held": 1,
        "persons": 1,
        "statement_appeals": 1,
        "open_reports": 2,
        "priority_reports": 1,
        "unreviewed_feedback": 1,
        "held_imports": 1,
        "waiting_replies": 1,
        "batches": 0,
    }
    assert counted.headers["cache-control"] == "no-store"
    assert without_key.status_code == 503


async def appeal_shown_decision(contributor: httpx.AsyncClient, contribution_id: str) -> None:
    """The contributor appeals the decision its contribution's page shows."""
    shown = (await contributor.get(f"/v1/contributions/{contribution_id}")).json()["decision"]
    sent = await contributor.post(
        f"/v1/contributions/{contribution_id}/appeal",
        json={"decision_id": shown["id"], "explanation": WHY},
    )
    assert sent.status_code == 200, sent.text


async def open_appeal_of(site: Site, statement_id: str) -> str:
    found = await site.one(
        "SELECT a.id FROM appeal a JOIN moderation_action m ON m.id = a.decision_id"
        " WHERE m.target_id = :id AND a.status = 'open'",
        id=UUID(statement_id),
    )
    return str(found.id)


def only_ids(value: Any) -> bool:
    """Whether an audit detail is an ID, none, or a list of IDs: never a word."""
    if value is None:
        return True
    if isinstance(value, list):
        return all(only_ids(each) for each in value)
    try:
        UUID(str(value))
    except ValueError:
        return False
    return True


async def held_by_api(contributor: httpx.AsyncClient, site: Site, said: str) -> str:
    """Words of the signed-up account the worker held for a moderator: the contribution's ID."""
    sent = await contributor.post(
        "/v1/contributions",
        json={
            "kind": "add_statement",
            "version": 1,
            "person_id": str(site.person.id),
            "text": said,
            "language": "fr",
            "source": {"url": KNOWN, "kind": "press_article"},
        },
    )
    assert sent.status_code == 201, sent.text
    site.clock.now = datetime.now(UTC)  # the worker's clock reaches what the API took
    await site.worker(FakeFetcher({KNOWN: received(KNOWN, article())})).run_once()
    contribution_id: str = sent.json()["id"]
    assert (await site.contribution(UUID(contribution_id))).status == "awaiting_review"
    return contribution_id


async def assert_complete_and_told(site: Site, decision: Any, events: list[Any]) -> None:
    """The decision is complete, named once in the audit by IDs only, and told: to the
    contributor (marked notified), or for a rejected report to its notifier."""
    moderator = await site.one("SELECT id FROM app_user WHERE handle = :h", h=MODERATOR_HANDLE)
    assert decision.facts.strip(), decision.action
    assert decision.ground.strip(), decision.action
    assert (decision.decided_by, decision.automated) == (moderator.id, False), decision.action
    named = [
        event
        for event in events
        if event.action == f"moderation.{decision.action}"
        and event.details.get("action_id") == str(decision.id)
    ]
    assert len(named) == 1, decision.action
    assert all(only_ids(value) for value in named[0].details.values()), named[0].details
    if decision.action == "reject_report":
        report = await site.one(
            "SELECT decision_sent_at FROM report WHERE decision_id = :id", id=decision.id
        )
        assert report.decision_sent_at is not None
        return
    assert decision.sent_to_author, decision.action
    assert decision.notified_at is not None, decision.action
    told = [e for e in events if e.action == "moderation.notified" and e.target_id == decision.id]
    assert len(told) == 1, decision.action


# S25c-c59 (AC1): every kind of decision a moderator takes on the site writes one complete
# decision (its facts, its ground, its moderator, its target) and one audit event
# `moderation.<action>` naming it by IDs only, next to the transitions and appeal events it
# causes; each is told: the contributor's mail marks it notified, a closed report's notifier
# gets its decision. (Built red group by group; this cross-check passed at once and was
# mutation-checked.)
async def test_every_kind_of_decision_writes_one_complete_action_and_its_notification(
    api: Api, mailer: RecordingMailer, site: Site
) -> None:
    await a_moderator(site.session_factory)
    async with api() as contributor, api() as public, api() as moderator:
        await signed_up(contributor, mailer, handle=SIGNED_UP)
        await as_moderator(moderator, mailer)
        # Held contributions: approved, refused, and the refusal appealed then kept.
        outside = await held_by_api(contributor, site, OUTSIDE)
        approved = await moderator.post(
            f"{PATH}/{outside}/approval",
            json=APPROVAL | {"expected_text": OUTSIDE, "attestations": ["persons_words"]},
        )
        assert approved.status_code == 200, approved.text
        refused = await refused_by_api(contributor, moderator, mailer, site)
        await appeal_shown_decision(contributor, refused)
        kept = await moderator.post(f"{PATH}/{refused}/rejection", json=REJECTION)
        assert kept.status_code == 200, kept.text
        # Proposed persons: one accepted, one refused.
        accepted = (await contributor.post("/v1/persons", json=PROPOSED)).json()["id"]
        other = PROPOSED | {"name": "Dominique Exemple", "wikidata_qid": OTHER_QID}
        declined = (await contributor.post("/v1/persons", json=other)).json()["id"]
        for answer in (
            await moderator.post(f"{PERSONS}/{accepted}/acceptance", json=ACCEPTANCE),
            await moderator.post(f"{PERSONS}/{declined}/rejection", json=REJECTION),
        ):
            assert answer.status_code == 200, answer.text
        # Statements: hidden on a report, restored on appeal, then removed on a legal ground;
        # a report rejected; hidden on another report, the hide kept on appeal.
        first_said = await published_by_api(contributor, site, TYPED)
        second_said = await published_by_api(contributor, site, SECOND_SAID)
        first = await statement_of(site, first_said)
        second = await statement_of(site, second_said)
        reasons = {"facts": HIDE_FACTS, "ground": HIDE_GROUND}
        hide_first = await reported_by_api(public, first, named=True)
        await moderator.post(f"{REPORTS}/{hide_first}/action", json={"action": "hide"} | reasons)
        await appeal_shown_decision(contributor, first_said)
        restored = await moderator.post(
            f"{APPEALS}/{await open_appeal_of(site, first)}/decision",
            json={"answer": "reverse"} | reasons,
        )
        assert restored.status_code == 200, restored.text
        legal = await reported_by_api(public, first, "other_illegal", named=True)
        await moderator.post(f"{REPORTS}/{legal}/action", json={"action": "remove_legal"} | reasons)
        rejected = await reported_by_api(public, second, "out_of_context", named=True)
        await moderator.post(f"{REPORTS}/{rejected}/rejection", json=REJECTION)
        hide_second = await reported_by_api(public, second, named=True)
        await moderator.post(f"{REPORTS}/{hide_second}/action", json={"action": "hide"} | reasons)
        await appeal_shown_decision(contributor, second_said)
        upheld = await moderator.post(
            f"{APPEALS}/{await open_appeal_of(site, second)}/decision",
            json={"answer": "uphold"} | reasons,
        )
        assert upheld.status_code == 200, upheld.text

    decisions = await site.rows(
        "SELECT id, action, target_id, facts_and_circumstances AS facts,"
        " legal_or_policy_ground AS ground, automated, decided_by, sent_to_author, notified_at"
        " FROM moderation_action ORDER BY created_at, id"
    )
    assert [d.action for d in decisions] == [
        *("approve", "reject", "reject", "approve", "reject"),
        *("hide", "restore", "remove_legal", "reject_report", "hide", "uphold"),
    ]
    events = await site.rows(
        "SELECT action, target_id, details FROM audit_event WHERE action LIKE 'moderation.%'"
        " OR action LIKE 'appeal.%' ORDER BY id"
    )
    for decision in decisions:
        await assert_complete_and_told(site, decision, events)
    # Every report closed by a decision got that decision, its notifier having an address.
    untold = await site.rows(
        "SELECT id FROM report WHERE decision_id IS NOT NULL AND decision_sent_at IS NULL"
    )
    assert untold == []
    appeal_events = sorted(e.action for e in events if e.action.startswith("appeal."))
    assert appeal_events == [
        *("appeal.received",) * 3,
        "appeal.reversed",
        *("appeal.upheld",) * 2,
    ]
