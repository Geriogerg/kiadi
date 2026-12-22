# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moderation of statements (roadmap S15): hide, restore, remove for a legal reason.

The fictional sitting of ``tests/fixtures/search`` with its hashing embedder, as the application
role. The moderator is fictional and the reasons are synthetic.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.handle_reply import HandleReply
from paroles.application.moderate_statement import ModerateStatement
from paroles.application.reject_report import RejectReport
from paroles.application.request_reply import RequestReply
from paroles.application.review_reports import ReadReport
from paroles.application.search_passages import SearchPassages
from paroles.application.send_report import SendReport
from paroles.domain.entities import AppUser
from paroles.domain.enums import (
    ModerationActionKind,
    ReplyCapacity,
    ReportCategory,
    ReportTargetType,
    StanceLabel,
    UserKind,
)
from paroles.domain.errors import (
    ConflictError,
    InvalidTransition,
    InvariantViolationError,
    ModerationRefusedError,
    NotFoundError,
)
from paroles.domain.ids import ReplyId, ReportId, StatementId, UserId, uuid7
from paroles.domain.moderation import Report
from paroles.domain.search import SearchFilters
from paroles.settings import Settings

from .conftest import PII_KEY

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
DECIDED = datetime(2026, 12, 9, 15, 30, tzinfo=UTC)
MODERATOR = "moderatrice-exemple"
# ASCII on purpose: a leak of the reasons is looked for in JSON documents.
FACTS = "Faits temoins : le compte rendu attribue cette phrase a une autre personne."
GROUND = "Fondement temoin : principe 1 du projet, uniquement les mots de la personne."
HOUSING = "Il faut relancer la construction de logements sociaux et encadrer les loyers"
LABELS = [StanceLabel.SUPPORTS, StanceLabel.SUPPORTS, StanceLabel.CONTRADICTS, StanceLabel.NUANCED]

Client = Callable[..., Any]


@pytest.fixture
async def moderator(uow_factory: Any) -> AppUser:
    """An administrator account with the role of moderator."""
    user = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle=MODERATOR,
        created_at=NOW,
        roles=("moderator",),
    )
    async with uow_factory() as uow:
        await uow.users.add(user)
        await uow.commit()
    return user


@pytest.fixture
async def classifier(
    sitting: Any, scripted_stance: Any, session_factory: async_sessionmaker[AsyncSession]
) -> Any:
    """Every passage of the sitting labelled by a script, its whole text as the evidence."""
    async with session_factory() as session:
        texts = list(await session.scalars(text("SELECT text FROM passage ORDER BY id")))
    return scripted_stance(
        {passage: (LABELS[n % len(LABELS)], passage, 0.9) for n, passage in enumerate(texts)}
    )


@pytest.fixture
def api(
    migrated_url: str, app_url: str, sitting: Any, classifier: Any, scripted_summary: Any
) -> Client:
    """``api()`` opens a client of an app that searches the sitting."""

    @asynccontextmanager
    async def open_api() -> AsyncIterator[httpx.AsyncClient]:
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=migrated_url,
            app_database_url=app_url,
            fingerprint_salt="not-a-real-salt",
        )
        models = ClaimModels(
            embedder=sitting.embedder,
            classifier=classifier,
            writer=scripted_summary(),
        )
        app = create_app(settings, claims=models)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
        await app.state.engine.dispose()

    return open_api


async def timeline(client: httpx.AsyncClient, person_id: Any) -> list[str]:
    """The IDs of every statement of the person's timeline, page after page."""
    found: list[str] = []
    cursor: str | None = None
    while True:
        params = {"limit": 50} | ({} if cursor is None else {"cursor": cursor})
        response = await client.get(f"/v1/persons/{person_id}/timeline", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        found.extend(item["statement_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return found


def moderate(uow_factory: Any) -> ModerateStatement:
    return ModerateStatement(uow_factory, clock=lambda: DECIDED)


async def hide(uow_factory: Any, statement_id: Any, **changes: Any) -> Any:
    """Hide a statement as the moderator, with the reasons of the tests."""
    options: dict[str, Any] = {"facts": FACTS, "ground": GROUND, "moderator_handle": MODERATOR}
    return await moderate(uow_factory).run(
        statement_id, ModerationActionKind.HIDE, **(options | changes)
    )


# S15-B4: nothing runs between the decision and the search: no index is rebuilt, no cache is
# emptied. The passage keeps its vector; it is its visibility that both indexes read.
async def test_a_hidden_statement_leaves_the_search_at_once(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    person = sitting.persons["A"]
    search = SearchPassages(uow_factory, sitting.embedder)
    vector = sitting.embedder.embed_query(HOUSING)

    async def each_index() -> tuple[list[Any], list[Any]]:
        async with SqlUnitOfWork(session_factory) as uow:
            lexical = await uow.lexical_index.search(person.id, HOUSING, SearchFilters(), limit=50)
            semantic = await uow.vector_index.search(
                person.id, sitting.embedder.model_id, vector, SearchFilters(), limit=50
            )
        return list(lexical), list(semantic)

    best = (await search.run(person.id, HOUSING, SearchFilters(), limit=5))[0]
    passage_id, statement_id = best.passage.id, best.passage.statement_id
    assert "logements sociaux" in best.passage.text
    # Found by the full text and by the vectors.
    assert best.lexical_rank is not None
    assert best.semantic_rank is not None
    lexical, semantic = await each_index()
    assert passage_id in lexical
    assert passage_id in semantic

    await hide(uow_factory, statement_id)

    after = await search.run(person.id, HOUSING, SearchFilters(), limit=50)
    assert after  # the other statements of the person are still found
    assert statement_id not in {hit.passage.statement_id for hit in after}
    lexical, semantic = await each_index()
    assert passage_id not in lexical
    assert passage_id not in semantic
    opted_in = await search.run(
        person.id, HOUSING, SearchFilters(include_unverifiable=True), limit=50
    )
    assert statement_id not in {hit.passage.statement_id for hit in opted_in}
    async with session_factory() as session:
        stored = (
            await session.execute(
                text(
                    "SELECT visibility, is_searchable, embedding IS NOT NULL AS embedded"
                    " FROM passage WHERE id = :id"
                ),
                {"id": passage_id},
            )
        ).one()
    assert tuple(stored) == ("hidden_moderated", False, True)


# S15-B5: every public read already filters on the visibility (search results stored for a
# share link included): the decision is enough, and a stored result is counted again without
# the passage.
async def test_a_hidden_statement_leaves_its_page_the_timeline_and_stored_results(
    api: Client, sitting: Any, uow_factory: Any, moderator: AppUser
) -> None:
    person = sitting.persons["A"]
    async with api() as client:
        search = await client.post(
            "/v1/claims/search", json={"person_id": str(person.id), "hypothesis": HOUSING}
        )
        assert search.status_code == 202, search.text
        query_id = search.json()["query_id"]
        assert (await client.get(f"/v1/claims/{query_id}/stream")).status_code == 200
        before = (await client.get(f"/v1/claims/{query_id}")).json()
        # A passage that counts in the conclusion, alone in its statement.
        shown = next(
            passage
            for passage in before["passages"]
            if passage["label"] == "supports"
            and [p["statement_id"] for p in before["passages"]].count(passage["statement_id"]) == 1
        )
        statement_id = shown["statement_id"]
        assert (await client.get(f"/v1/statements/{statement_id}")).status_code == 200
        assert (await client.get(f"/v1/statements/{statement_id}/revisions")).status_code == 200
        listed = await timeline(client, person.id)
        assert statement_id in listed

        await hide(uow_factory, statement_id)

        page = await client.get(f"/v1/statements/{statement_id}")
        revisions = await client.get(f"/v1/statements/{statement_id}/revisions")
        after_timeline = await timeline(client, person.id)
        stored = await client.get(f"/v1/claims/{query_id}")

    for response in (page, revisions):
        assert response.status_code == 404, response.text
        assert response.headers["content-type"] == "application/problem+json"
    assert after_timeline == [item for item in listed if item != statement_id]
    assert stored.status_code == 200, stored.text
    after = stored.json()
    assert [passage["passage_id"] for passage in after["passages"]] == [
        passage["passage_id"]
        for passage in before["passages"]
        if passage["passage_id"] != shown["passage_id"]
    ]
    # The conclusion is computed again from the labels still shown: one "supports" fewer.
    assert before["conclusion"] is not None
    assert after["conclusion"]["counts"] == before["conclusion"]["counts"] | {
        "supports": before["conclusion"]["counts"]["supports"] - 1
    }
    assert after["stats"]["missing"] == before["stats"]["missing"] + 1
    # No sentence of a summary rests on a passage that is no longer shown.
    cited = {
        passage_id
        for sentence in (after["summary"] or {"sentences": []})["sentences"]
        for passage_id in sentence["passage_ids"]
    }
    assert shown["passage_id"] not in cited


async def rows(session_factory: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> Any:
    async with session_factory() as session:
        return list(await session.execute(text(sql), params))


async def written(session_factory: async_sessionmaker[AsyncSession], statement_id: Any) -> Any:
    """What a decision writes about a statement: its visibility, its revisions, the actions
    and the audit events of moderation."""
    visibility = await rows(
        session_factory, "SELECT visibility FROM statement WHERE id = :id", id=statement_id
    )
    revisions = await rows(
        session_factory,
        "SELECT revision, reason, author_id, data FROM revision"
        " WHERE entity_type = 'statement' AND entity_id = :id ORDER BY revision",
        id=statement_id,
    )
    actions = await rows(session_factory, "SELECT * FROM moderation_action ORDER BY created_at")
    events = await rows(
        session_factory,
        "SELECT action, actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action LIKE 'moderation.%' ORDER BY created_at",
    )
    return visibility[0].visibility, revisions, actions, events


async def a_statement(session_factory: async_sessionmaker[AsyncSession], person: Any) -> Any:
    found = await rows(
        session_factory,
        "SELECT id FROM statement WHERE person_id = :person ORDER BY id LIMIT 1",
        person=person.id,
    )
    return found[0].id


class AuditDown(SqlUnitOfWork):
    """A unit of work whose audit log refuses every event: the last write of a decision."""

    async def __aenter__(self) -> "AuditDown":
        await super().__aenter__()
        self.audit = self  # type: ignore[assignment]  # only ``record`` is called
        return self

    async def record(self, *_args: Any, **_details: Any) -> None:
        raise RuntimeError("the audit log is down (test)")


# S15-B6
async def test_an_action_writes_its_reasons_a_revision_and_an_audit_entry(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = await a_statement(session_factory, sitting.persons["A"])

    decided = await hide(uow_factory, statement_id, facts=f"  {FACTS}\n", ground=f" {GROUND} ")

    visibility, revisions, [action], [event] = await written(session_factory, statement_id)
    assert visibility == "hidden_moderated"
    assert decided.id == action.id
    assert (action.target_type, action.target_id, action.action) == (
        "statement",
        statement_id,
        "hide",
    )
    assert (action.facts_and_circumstances, action.legal_or_policy_ground) == (FACTS, GROUND)
    assert (action.decided_by, action.automated) == (moderator.id, False)
    assert (action.report_id, action.notified_at) == (None, None)
    assert action.created_at is not None
    # The revision tells the public that the statement was moderated, in fixed words: neither
    # the facts nor the ground.
    assert [revision.revision for revision in revisions] == [1, 2]
    last = revisions[-1]
    assert (last.reason, last.author_id) == ("moderation: hidden pending review", moderator.id)
    assert last.data["visibility"] == "hidden_moderated"
    assert (event.action, event.actor_id) == ("moderation.hide", moderator.id)
    assert (event.target_type, event.target_id) == ("statement", statement_id)
    assert event.details == {"action_id": str(action.id), "report_id": None, "report_ids": []}


@pytest.mark.parametrize(
    "account",
    # A person's account cannot hold the moderator's role (migration 0040): an importer's
    # role is not a moderator's.
    ["unknown", "bot", "importer", "administrator without the role", "deleted"],
)
async def test_only_a_moderator_account_takes_an_action(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
    account: str,
) -> None:
    accounts = {
        "bot": AppUser(id=UserId(uuid7()), kind=UserKind.BOT, handle="bot:temoin", created_at=NOW),
        "importer": AppUser(
            id=UserId(uuid7()),
            kind=UserKind.HUMAN,
            handle="lectrice-exemple",
            created_at=NOW,
            roles=("importer",),
        ),
        "administrator without the role": AppUser(
            id=UserId(uuid7()), kind=UserKind.ADMIN, handle="admin-exemple", created_at=NOW
        ),
        "deleted": AppUser(
            id=UserId(uuid7()),
            kind=UserKind.ADMIN,
            handle="ancienne-moderatrice",
            created_at=NOW,
            roles=("moderator",),
            deleted_at=NOW,
        ),
    }
    handle = "personne-inconnue"
    if account in accounts:
        handle = accounts[account].handle
        async with uow_factory() as uow:
            await uow.users.add(accounts[account])
            await uow.commit()
    statement_id = await a_statement(session_factory, sitting.persons["A"])

    with pytest.raises(ModerationRefusedError, match="not a moderator") as refused:
        await hide(uow_factory, statement_id, moderator_handle=handle)

    assert handle in str(refused.value)
    visibility, revisions, actions, events = await written(session_factory, statement_id)
    assert (visibility, len(revisions), actions, events) == ("public", 1, [], [])


async def test_a_refused_or_failed_action_changes_nothing(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = await a_statement(session_factory, sitting.persons["A"])

    for reasons in ({"facts": "  "}, {"ground": ""}, {"facts": "Motif temoin. " * 400}):
        with pytest.raises(InvariantViolationError) as blank:
            await hide(uow_factory, statement_id, **reasons)
        assert "temoin" not in str(blank.value)
    with pytest.raises(NotFoundError):
        await hide(uow_factory, StatementId(uuid7()))
    with pytest.raises(InvalidTransition):  # nothing to restore: it is public
        await moderate(uow_factory).run(
            statement_id,
            ModerationActionKind.RESTORE,
            facts=FACTS,
            ground=GROUND,
            moderator_handle=MODERATOR,
        )
    # The last write fails: the visibility, the revision and the action go with it.
    with pytest.raises(RuntimeError, match="audit log is down"):
        await hide(lambda: AuditDown(session_factory), statement_id)

    visibility, revisions, actions, events = await written(session_factory, statement_id)
    assert (visibility, len(revisions), actions, events) == ("public", 1, [], [])

    await hide(uow_factory, statement_id)
    with pytest.raises(InvalidTransition):  # hidden once
        await hide(uow_factory, statement_id)
    visibility, revisions, actions, events = await written(session_factory, statement_id)
    assert (visibility, len(revisions), len(actions), len(events)) == ("hidden_moderated", 2, 1, 1)


async def reported(uow_factory: Any, target_type: str, target_id: Any) -> Report:
    """A notice about a statement or a passage, as the intake records it (synthetic)."""
    report = Report(
        id=ReportId(uuid7()),
        target_type=ReportTargetType(target_type),
        target_id=target_id,
        category=ReportCategory.WRONG_ATTRIBUTION,
        explanation="Explication temoin : cette phrase est attribuee a tort.",
    )
    async with uow_factory() as uow:
        await uow.reports.add(report)
        await uow.commit()
    return report


async def report_states(session_factory: async_sessionmaker[AsyncSession]) -> dict[Any, Any]:
    """(status, decided_at) of every report, by ID."""
    found = await rows(session_factory, "SELECT id, status, decided_at FROM report")
    return {row.id: (row.status, row.decided_at) for row in found}


# S15-B7
async def test_an_action_on_a_report_closes_it(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first, other = (
        row.id
        for row in await rows(
            session_factory,
            "SELECT id FROM statement WHERE person_id = :person ORDER BY id LIMIT 2",
            person=sitting.persons["A"].id,
        )
    )
    [passage] = await rows(
        session_factory, "SELECT id FROM passage WHERE statement_id = :id LIMIT 1", id=first
    )
    on_statement = await reported(uow_factory, "statement", first)
    on_passage = await reported(uow_factory, "passage", passage.id)
    elsewhere = await reported(uow_factory, "statement", other)
    reject = RejectReport(uow_factory, clock=lambda: DECIDED)
    reasons = {"facts": f" {FACTS} ", "ground": f"{GROUND}\n", "moderator_handle": MODERATOR}

    # A report of another statement, or one that does not exist, is refused: nothing changes.
    with pytest.raises(ConflictError, match="another statement"):
        await hide(uow_factory, first, report_id=elsewhere.id)
    with pytest.raises(NotFoundError):
        await hide(uow_factory, first, report_id=ReportId(uuid7()))
    visibility, revisions, actions, events = await written(session_factory, first)
    assert (visibility, len(revisions), actions, events) == ("public", 1, [], [])
    assert set((await report_states(session_factory)).values()) == {("received", None)}

    decided = await hide(uow_factory, first, report_id=on_passage.id)

    states = await report_states(session_factory)
    assert states[on_passage.id] == ("actioned", DECIDED)
    # S25c (Q9): the hide closes every open notice about the statement, with the same decision.
    assert states[on_statement.id] == ("actioned", DECIDED)
    assert states[elsewhere.id] == ("received", None)
    visibility, _, [action], [event] = await written(session_factory, first)
    assert (visibility, action.id, action.report_id) == (
        "hidden_moderated",
        decided.id,
        on_passage.id,
    )
    # Its audit event lists the reports it closed, by their IDs only (schema review of S25c-1).
    assert event.details == {
        "action_id": str(decided.id),
        "report_id": str(on_passage.id),
        "report_ids": sorted([str(on_passage.id), str(on_statement.id)]),
    }

    # Rejecting takes no action on the statement, and needs its reasons as much.
    for blank in ({"facts": " "}, {"ground": ""}):
        with pytest.raises(InvariantViolationError):
            await reject.run(elsewhere.id, **(reasons | blank))
    with pytest.raises(ModerationRefusedError):
        await reject.run(elsewhere.id, **(reasons | {"moderator_handle": "bot:exemple"}))
    with pytest.raises(NotFoundError):
        await reject.run(ReportId(uuid7()), **reasons)
    assert (await report_states(session_factory))[elsewhere.id] == ("received", None)

    rejection = await reject.run(elsewhere.id, **reasons)

    assert (await report_states(session_factory))[elsewhere.id] == ("rejected", DECIDED)
    visibility, revisions, _, _ = await written(session_factory, other)
    assert (visibility, len(revisions)) == ("public", 1)
    [rejected] = await rows(
        session_factory,
        "SELECT actor_id, target_type, target_id, details FROM audit_event"
        " WHERE action = 'moderation.reject_report'",
    )
    assert (rejected.actor_id, rejected.target_type, rejected.target_id) == (
        moderator.id,
        "report",
        elsewhere.id,
    )
    # S25c: a rejection is a decision; its reasons stay with it, never in the audit log.
    assert rejected.details == {"action_id": str(rejection.id), "report_id": str(elsewhere.id)}
    [_, recorded] = (await written(session_factory, first))[2]
    assert (recorded.id, recorded.target_type, recorded.action) == (
        rejection.id,
        "report",
        "reject_report",
    )
    assert (recorded.facts_and_circumstances, recorded.legal_or_policy_ground) == (FACTS, GROUND)

    # A closed report never moves, and no decision is taken in its name.
    with pytest.raises(InvalidTransition):
        await reject.run(elsewhere.id, **reasons)
    with pytest.raises(InvalidTransition):
        await reject.run(on_passage.id, **reasons)
    with pytest.raises(InvalidTransition):
        await hide(uow_factory, other, report_id=elsewhere.id)
    assert (await written(session_factory, other))[0] == "public"
    assert (await report_states(session_factory))[on_passage.id] == ("actioned", DECIDED)


# S15-B8
async def test_restoring_brings_the_statement_back_and_its_history_tells_nothing_of_the_hidden_time(
    api: Client, sitting: Any, uow_factory: Any, moderator: AppUser
) -> None:
    person = sitting.persons["A"]
    search = SearchPassages(uow_factory, sitting.embedder)
    best = (await search.run(person.id, HOUSING, SearchFilters(), limit=5))[0]
    statement_id = best.passage.statement_id
    await hide(uow_factory, statement_id)
    assert (await search.run(person.id, HOUSING, SearchFilters(), limit=5))[0].passage != (
        best.passage
    )

    restored = await moderate(uow_factory).run(
        statement_id,
        ModerationActionKind.RESTORE,
        facts="Faits temoins : la verification a confirme l'attribution.",
        ground=GROUND,
        moderator_handle=MODERATOR,
    )

    assert restored.action is ModerationActionKind.RESTORE
    # The same passage, found again by the full text and by the vectors: nothing was rebuilt.
    again = (await search.run(person.id, HOUSING, SearchFilters(), limit=5))[0]
    assert again.passage == best.passage
    assert (again.lexical_rank, again.semantic_rank) == (best.lexical_rank, best.semantic_rank)
    async with api() as client:
        page = await client.get(f"/v1/statements/{statement_id}")
        history = await client.get(f"/v1/statements/{statement_id}/revisions")
    assert page.status_code == 200, page.text
    assert history.status_code == 200, history.text
    third, second, first = history.json()["revisions"]
    assert [item["revision"] for item in (third, second, first)] == [3, 2, 1]
    # Fixed words, signed by the moderation; neither the facts, the ground nor who decided.
    assert (second["reason"], third["reason"]) == (
        "moderation: hidden pending review",
        "moderation: restored",
    )
    for moderated in (second, third):
        assert moderated["author"] == {"handle": None, "kind": "moderation"}
        # A version that was not public, or a change from one: nothing else is told.
        assert moderated["withheld"] is True
        assert (moderated["text_diff"], moderated["changes"], moderated["technical"]) == (
            None,
            [],
            False,
        )
    assert (first["created"], first["withheld"]) == (True, False)
    for public in (page.text, history.text):
        assert "temoin" not in public.casefold()
        assert "hidden_moderated" not in public


REWRITES = [
    "UPDATE moderation_action SET facts_and_circumstances = 'Autres faits.'",
    "UPDATE moderation_action SET legal_or_policy_ground = 'Autre fondement.'",
    "UPDATE moderation_action SET action = 'restore'",
    "UPDATE moderation_action SET target_id = uuidv7()",
    "UPDATE moderation_action SET decided_by = NULL",
    "UPDATE moderation_action SET report_id = NULL",
    "UPDATE moderation_action SET created_at = now()",
    "UPDATE moderation_action SET notified_at = now(), facts_and_circumstances = 'Autres faits.'",
    "DELETE FROM moderation_action",
    "TRUNCATE moderation_action",
]


# S15-B9: a decision and its reasons are a legal record: the application adds decisions, and
# rewrites or deletes none.
async def test_the_app_role_cannot_rewrite_a_moderation_action(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = await a_statement(session_factory, sitting.persons["A"])
    decided = await hide(uow_factory, statement_id)

    for rewrite in REWRITES:
        async with session_factory() as session:
            with pytest.raises(ProgrammingError, match="permission denied"):
                await session.execute(text(rewrite))
    # All that may change: when the author of the content was told of the decision.
    async with session_factory() as session, session.begin():
        await session.execute(
            text("UPDATE moderation_action SET notified_at = now() WHERE id = :id"),
            {"id": decided.id},
        )

    [action] = (await written(session_factory, statement_id))[2]
    assert (action.facts_and_circumstances, action.legal_or_policy_ground) == (FACTS, GROUND)
    assert (action.action, action.decided_by) == ("hide", moderator.id)
    assert action.notified_at is not None


# S15 review: each form counts what a client sent under the client's own lock, so that two
# requests at once cannot both pass the limit; a form never waits for the other one.
async def test_one_client_is_locked_while_its_notice_or_its_request_is_counted(
    uow_factory: Any,
) -> None:
    client, other = "a" * 64, "b" * 64
    async with uow_factory() as holder:
        await holder.reports.lock_client(client)
        async with uow_factory() as elsewhere:
            await asyncio.wait_for(elsewhere.reports.lock_client(other), timeout=5)
            # The same client asks for a right of reply meanwhile: counted apart.
            await asyncio.wait_for(elsewhere.replies.lock_client(client), timeout=5)
        async with uow_factory() as same_client:
            waiting = asyncio.ensure_future(same_client.reports.lock_client(client))
            await asyncio.sleep(0.3)
            assert not waiting.done()  # its second notice waits for the first one
            await holder.commit()  # the transaction ends: the lock goes with it
            await asyncio.wait_for(waiting, timeout=5)


# S15 review: what a request or a decision writes is one transaction. When the audit log
# refuses its entry (the last write), nothing of the request or of the decision stays.
async def test_nothing_stays_of_a_request_or_a_decision_whose_audit_entry_fails(
    sitting: Any,
    uow_factory: Any,
    moderator: AppUser,
    recording_mailer: Any,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    statement_id = await a_statement(session_factory, sitting.persons["A"])
    mailer, cipher = recording_mailer(), FernetCipher(PII_KEY)
    limits: dict[str, Any] = {
        "site_url": "https://paroles.example",
        "rate_limit": 5,
        "rate_window_s": 3600,
    }
    notice = {
        "target_type": ReportTargetType.STATEMENT,
        "target_id": statement_id,
        "category": ReportCategory.DEFAMATION,
        "explanation": "Explication temoin : cette phrase est attribuee a tort.",
        "reporter_name": "Camille Exemple",
        "reporter_email": "camille.temoin@example.org",
        "good_faith": True,
        "fingerprint": "empreinte-temoin",
    }
    request = {
        "statement_id": StatementId(statement_id),
        "requester_name": "Personne A",
        "requester_capacity": ReplyCapacity.PERSON,
        "requester_email": "personne.a@example.org",
        "text": "Reponse temoin : ce propos repondait a une question precise.",
        "fingerprint": "empreinte-temoin",
    }

    def down() -> AuditDown:
        return AuditDown(session_factory)

    async def stored() -> tuple[Any, ...]:
        """Every notice and every request with its status, and their audit events."""
        return (
            await rows(session_factory, "SELECT id, status, decided_at FROM report ORDER BY id"),
            await rows(
                session_factory,
                "SELECT id, status, identity_check, published_at FROM right_of_reply ORDER BY id",
            ),
            await rows(
                session_factory,
                "SELECT action FROM audit_event WHERE action LIKE 'report.%'"
                " OR action LIKE 'reply.%' ORDER BY created_at, id",
            ),
        )

    # Receiving: neither the notice nor the request is kept, and no acknowledgment leaves.
    with pytest.raises(RuntimeError, match="audit log is down"):
        await SendReport(down, cipher, mailer, **limits).run(**notice)
    with pytest.raises(RuntimeError, match="audit log is down"):
        await RequestReply(down, cipher, mailer, max_chars=5000, **limits).run(**request)
    assert await stored() == ([], [], [])
    assert mailer.sent == []

    report = await SendReport(uow_factory, cipher, mailer, **limits).run(**notice)
    reply = await RequestReply(uow_factory, cipher, mailer, max_chars=5000, **limits).run(**request)
    report_id, reply_id = ReportId(UUID(report.reference)), ReplyId(UUID(reply.reference))
    before = await stored()
    who = {"moderator_handle": MODERATOR}

    # Reading who sent a notice would put it in review: it stays as it was.
    with pytest.raises(RuntimeError, match="audit log is down"):
        await ReadReport(down, cipher).run(report_id, **who)
    # Rejecting a notice, checking who asks for a reply, refusing it: the same.
    with pytest.raises(RuntimeError, match="audit log is down"):
        await RejectReport(down).run(report_id, facts=FACTS, ground=GROUND, **who)
    with pytest.raises(RuntimeError, match="audit log is down"):
        await HandleReply(down).verify(reply_id, means="Courriel officiel temoin.", **who)
    with pytest.raises(RuntimeError, match="audit log is down"):
        await HandleReply(down).refuse(reply_id, reason="Motif temoin.", **who)
    assert await stored() == before
