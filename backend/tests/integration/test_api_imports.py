# SPDX-License-Identifier: AGPL-3.0-or-later
"""The upload of a file of entries on the site (roadmap S37, ADR-0037): ``POST /v1/imports``
takes the file's bytes as they are, reads them as `paroles import` reads a file, and answers
the batch, or the report of every error. A route of a session: an importer's only. Fictional
persons and invented words only."""

import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api import imports as imports_api
from paroles.application.add_moderator import add_moderator, seal_address
from paroles.application.importer_role import grant_importer
from paroles.domain.accounts import TERMS_VERSION
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entities import AppUser, Person
from paroles.domain.enums import DataLayer, PersonKind, UserKind
from paroles.domain.ids import ContributionId, PersonId, UserId, uuid7
from paroles.ports.repositories import ChangeContext

from .conftest import AUTH_SECRET, HANDLE, PII_KEY, Api, account_api, link_for, signed_up

# Every test has the person of its files on the site.
pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("person")]

PATH = "/v1/imports"
PROBLEM_JSON = "application/problem+json"
NDJSON = {"Content-Type": "application/x-ndjson"}
QID = "Q100000001"
PAGE = "https://www.journal-fictif.fr/politique/entretien-fictif"
OLDER_TERMS = "2026-12-16"
MARKER = "mot-temoin-9c41"  # words of a line: never in a log


def entry(**changes: Any) -> dict[str, Any]:
    source = {"url": PAGE, "kind": "press_article", "license": "cc-by-4.0"}
    source.update(changes.pop("source", {}))
    return {
        "format": "paroles.statement/1",
        "person": {"wikidata_qid": QID},
        "text": "Nous ouvrirons les bibliothèques le dimanche dans chaque quartier.",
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


def file_of(*entries: dict[str, Any]) -> bytes:
    return b"".join(json.dumps(each, ensure_ascii=False).encode() + b"\n" for each in entries)


TWO = file_of(entry(), entry(text="Nous rénoverons toutes les écoles du canton."))


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
def api(migrated_url: str, app_url: str, mailer: RecordingMailer) -> Api:
    return account_api(migrated_url, app_url, mailer)


@pytest.fixture
async def person(session_factory: async_sessionmaker[AsyncSession]) -> Person:
    registry = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.BOT,
        handle="bot:registre",
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    found = Person(
        id=PersonId(uuid7()),
        display_name="Personne Fictive",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid=QID,
    )
    async with SqlUnitOfWork(session_factory) as uow:
        await uow.users.add(registry)
        await uow.persons.add(found, ChangeContext(author_id=registry.id, reason="test"))
        await uow.commit()
    return found


async def an_importer(
    client: Any, mailer: RecordingMailer, uow_factory: Any, **changes: Any
) -> None:
    """Sign up, open the link, and take the importer's role from the maintainer."""
    await signed_up(client, mailer, **changes)
    await grant_importer(uow_factory(), HANDLE)


async def batches(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT kind, status FROM contribution WHERE kind = 'import_batch'")
        )
        return [tuple(row) for row in rows]


async def withdrawn(uow_factory: Callable[[], SqlUnitOfWork], batch_id: UUID) -> None:
    """Withdraw a batch as its importer would: it still counts in the day's limit."""
    async with uow_factory() as uow:
        batch = await uow.contributions.get(ContributionId(batch_id))
        assert batch is not None
        await uow.contributions.set_status(
            replace(batch.apply(ContributionEvent.WITHDRAW), decided_at=datetime.now(UTC))
        )
        await uow.commit()


async def upload(client: Any, data: bytes, licence: str = "cc-by-4.0", **headers: str) -> Any:
    return await client.post(
        PATH, params={"licence": licence}, content=data, headers=NDJSON | headers
    )


# --- a24 through the API ---------------------------------------------------------------------


async def test_an_importer_uploads_a_file_and_follows_its_batch(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await an_importer(client, mailer, uow_factory)
        answer = await upload(client, TWO)

    assert answer.status_code == 201, answer.text
    body = answer.json()
    assert (body["entries"], body["skipped"]) == (2, [])
    assert answer.headers["location"] == f"/v1/contributions/{body['id']}"
    assert answer.headers["cache-control"] == "no-store"
    assert await batches(session_factory) == [("import_batch", "submitted")]


# --- a25 through the API: the report ----------------------------------------------------------


async def test_a_file_with_errors_is_answered_with_its_report_and_nothing_is_stored(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    with_key = entry()
    with_key["source"] = {**with_key["source"], f"cle-{MARKER}": MARKER}
    data = (
        file_of(entry())
        + b"{pas du json\n"
        + file_of(with_key, entry(person={"wikidata_qid": "Q100000099"}))
    )
    async with api() as client:
        await an_importer(client, mailer, uow_factory)
        format_refused = await upload(client, data)
        rules_refused = await upload(client, file_of(entry(person={"wikidata_qid": "Q100000099"})))

    assert format_refused.status_code == 422, format_refused.text
    assert format_refused.headers["content-type"] == PROBLEM_JSON
    assert format_refused.headers["cache-control"] == "no-store"
    assert format_refused.json()["errors"] == [
        {
            "loc": ["body", 2],
            "msg": "not valid JSON: Expecting property name enclosed in double quotes (column 2)",
            "type": "not_json",
        },
        {
            "loc": ["body", 3, "source"],
            "msg": "Extra inputs are not permitted",
            "type": "unknown_field",
        },
    ]
    assert MARKER not in format_refused.text
    assert rules_refused.status_code == 422, rules_refused.text
    assert rules_refused.json()["errors"] == [
        {
            "loc": ["body", 1, "person", "wikidata_qid"],
            "msg": "no person of the site has this Wikidata ID",
            "type": "unknown_person",
        }
    ]
    assert await batches(session_factory) == []


async def test_a_long_report_ends_by_saying_it_was_cut(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
) -> None:
    async with api(import_upload_max_errors=2) as client:
        await an_importer(client, mailer, uow_factory)
        answer = await upload(client, b"[]\n" * 5)

    assert answer.status_code == 422, answer.text
    assert [issue["type"] for issue in answer.json()["errors"]] == [
        "invalid",
        "invalid",
        "too_many_errors",
    ]
    assert answer.json()["errors"][-1]["loc"] == ["body"]


# --- a32 ---------------------------------------------------------------------------------------


async def test_an_account_without_the_importer_role_is_refused(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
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
    async with api() as signed_out, api() as reader, api() as moderator:
        nobody = await upload(signed_out, TWO)
        await signed_up(reader, mailer)
        a_reader = await upload(reader, TWO)
        token = await link_for(moderator, mailer, "/v1/auth/login-link", {"email": address})
        assert (await moderator.post("/v1/auth/session", json={"token": token})).status_code == 200
        a_moderator = await upload(moderator, TWO)

    assert nobody.status_code == 401, nobody.text
    for refused in (a_reader, a_moderator):
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"] == "Only an importer's account uploads a file of entries."
        assert refused.headers["cache-control"] == "no-store"
    assert await batches(session_factory) == []


# --- a33, a36 ------------------------------------------------------------------------------------


async def test_a_file_over_the_limits_is_refused(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    three = file_of(*(entry(text=f"Phrase inventée numéro {n}.") for n in range(3)))
    async with (
        api(import_upload_max_bytes=len(three) - 1) as small,
        api(import_upload_max_entries=2) as few,
    ):
        await an_importer(small, mailer, uow_factory)
        too_large = await upload(small, three)
        few.cookies = small.cookies
        too_many = await upload(few, three)

    assert too_large.status_code == 413, too_large.text
    assert too_large.headers["content-type"] == PROBLEM_JSON
    assert too_many.status_code == 422, too_many.text
    assert [(issue["loc"], issue["type"]) for issue in too_many.json()["errors"]] == [
        (["body"], "too_many_entries")
    ]
    assert await batches(session_factory) == []


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xef\xbb\xbf" + TWO, "byte_order_mark"),
        (TWO.replace("bibliothèques".encode(), b"biblioth\xe8ques"), "not_utf8"),
    ],
)
async def test_a_file_with_a_bom_or_invalid_utf8_is_refused_as_the_cli_refuses_it(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    data: bytes,
    code: str,
) -> None:
    async with api() as client:
        await an_importer(client, mailer, uow_factory)
        answer = await upload(client, data)

    assert answer.status_code == 422, answer.text
    assert [(issue["loc"], issue["type"]) for issue in answer.json()["errors"]] == [
        (["body", 1], code)
    ]


# --- a34, a35 ------------------------------------------------------------------------------------


async def test_an_upload_needs_the_terms_in_force(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        with monkeypatch.context() as patched:
            patched.setattr("paroles.application.accounts.TERMS_VERSION", OLDER_TERMS)
            await an_importer(client, mailer, uow_factory, terms_version=OLDER_TERMS)
        refused = await upload(client, TWO)
        nothing = await batches(session_factory)
        await client.post("/v1/account/terms", json={"terms_version": TERMS_VERSION})
        accepted = await upload(client, TWO)

    assert refused.status_code == 409, refused.text
    assert refused.json()["errors"] == [
        {"loc": ["body", "terms_version"], "msg": "outdated", "type": "outdated"}
    ]
    assert nothing == []
    assert accepted.status_code == 201, accepted.text


async def test_uploads_are_limited_per_day_withdrawn_ones_counted(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api(import_upload_limit=1) as client:
        await an_importer(client, mailer, uow_factory)
        first = await upload(client, TWO)
        await withdrawn(uow_factory, UUID(first.json()["id"]))
        second = await upload(client, TWO)

    assert first.status_code == 201, first.text
    assert second.status_code == 429, second.text
    assert int(second.headers["retry-after"]) > 0
    assert await batches(session_factory) == [("import_batch", "withdrawn")]


# Review of S37a: an account past its files of the day, or on older CGU, is answered before a
# byte of its file is read: a file it sends is never parsed (a refused one would not count).
async def test_the_account_is_checked_before_its_file_is_read(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[bytes] = []
    reader = imports_api._read

    def recorded(data: bytes, settings: Any) -> Any:
        read.append(data)
        return reader(data, settings)

    monkeypatch.setattr(imports_api, "_read", recorded)
    unreadable = b"{pas du json\n"
    async with api(import_upload_limit=1) as client:
        with monkeypatch.context() as patched:
            patched.setattr("paroles.application.accounts.TERMS_VERSION", OLDER_TERMS)
            await an_importer(client, mailer, uow_factory, terms_version=OLDER_TERMS)
        outdated = await upload(client, unreadable)
        await client.post("/v1/account/terms", json={"terms_version": TERMS_VERSION})
        first = await upload(client, TWO)
        over = await upload(client, unreadable)

    assert (outdated.status_code, outdated.json()["errors"][0]["type"]) == (409, "outdated")
    assert first.status_code == 201, first.text
    assert over.status_code == 429, over.text
    assert read == [TWO]


# --- a37, a38 ------------------------------------------------------------------------------------


async def test_an_upload_from_another_origin_stores_nothing(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with api() as client:
        await an_importer(client, mailer, uow_factory)
        forged = await upload(client, TWO, Origin="https://autre-site.example")

    assert forged.status_code == 403, forged.text
    assert forged.headers["cache-control"] == "no-store"
    assert await batches(session_factory) == []


async def test_nothing_of_the_file_reaches_the_logs(
    api: Api,
    mailer: RecordingMailer,
    uow_factory: Callable[[], SqlUnitOfWork],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    marked = file_of(entry(text=f"Une phrase inventée qui porte le {MARKER}."))
    caplog.set_level(logging.DEBUG)
    async with api(log_level="DEBUG") as client:
        await an_importer(client, mailer, uow_factory)
        stored = await upload(client, marked)
        refused = await upload(client, marked + b"{" + MARKER.encode() + b"\n")

    assert (stored.status_code, refused.status_code) == (201, 422)
    assert MARKER not in caplog.text
    assert MARKER not in capsys.readouterr().out
    assert MARKER not in refused.text
