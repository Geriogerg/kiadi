# SPDX-License-Identifier: AGPL-3.0-or-later
"""The moderators read readers' feedback on stance labels and review each once (roadmap S25c,
ADR-0036).

A feedback is read with the label it disagrees with and the method that gave it, the passage,
who spoke, and the hypothesis while a search of it is still stored. A moderator keeps it for the
evaluation, or dismisses it, which erases its comment at once. The fictional sitting of
``tests/fixtures/search``, as the application role; synthetic comments, a fictional moderator.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.application.feedback_desk import FeedbackDesk
from paroles.domain.entities import AppUser
from paroles.domain.enums import StanceLabel, UserKind, Visibility
from paroles.domain.errors import ModerationRefusedError
from paroles.domain.ids import UserId, uuid7

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
COMMENT = "Commentaire témoin : ce passage parle d'un autre sujet."
STORED = "il faut une ligne de train de plus entre les villages"


def a_moderator(*, roles: tuple[str, ...] = ("moderator",)) -> AppUser:
    return AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle=f"modo-{uuid4().hex[:8]}",
        created_at=NOW,
        roles=roles,
    )


async def feedback_on(
    session_factory: async_sessionmaker[AsyncSession],
    passage: Any,
    *,
    age: str,
    suggested: str | None,
    comment: str | None,
    stored: str | None,
) -> UUID:
    """A feedback sent ``age`` ago on a label of ``passage``; a search of its hypothesis is
    still stored when ``stored`` is its normalized form."""
    hypothesis_hash = uuid4().hex * 2
    async with session_factory() as session, session.begin():
        judgment = (
            await session.execute(
                text(
                    "INSERT INTO stance_judgment (passage_id, hypothesis_hash, label, engine,"
                    " engine_version, prompt_version) VALUES (:passage, :hash, 'supports',"
                    " 'nli', 'nli-fictif@1', 'nli.md@abc123') RETURNING id"
                ),
                {"passage": passage.id, "hash": hypothesis_hash},
            )
        ).scalar_one()
        if stored is not None:
            await session.execute(
                text(
                    "INSERT INTO claim_query (person_id, hypothesis_raw, hypothesis_norm,"
                    " hypothesis_hash, method_version, filters) VALUES (:person, :raw, :norm,"
                    " :hash, '{}', '{}')"
                ),
                {
                    "person": passage.person_id,
                    "raw": stored.capitalize(),
                    "norm": stored,
                    "hash": hypothesis_hash,
                },
            )
        found: UUID = (
            await session.execute(
                text(
                    "INSERT INTO stance_feedback (stance_judgment_id, suggested_label, comment,"
                    " created_at) VALUES (:judgment, :suggested, :comment,"
                    " now() - CAST(:age AS interval)) RETURNING id"
                ),
                {"judgment": judgment, "suggested": suggested, "comment": comment, "age": age},
            )
        ).scalar_one()
    return found


async def passages(session_factory: async_sessionmaker[AsyncSession]) -> list[Any]:
    async with session_factory() as session:
        found = await session.execute(
            text(
                "SELECT p.id, p.text, p.statement_id, p.person_id, s.display_name"
                " FROM passage p JOIN person s ON s.id = p.person_id ORDER BY p.id LIMIT 2"
            )
        )
        return list(found)


# S25c-c55: a moderator reads each feedback with the label it disagrees with and its method,
# the passage and who spoke, and the hypothesis while a search of it is stored; oldest first,
# page by page. Only a moderator reads them.
async def test_feedback_is_listed_with_the_label_shown_its_method_passage_and_search_if_stored(
    sitting: Any, uow_factory: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    moderator, reader = a_moderator(), a_moderator(roles=())
    async with uow_factory() as uow:
        await uow.users.add(moderator)
        await uow.users.add(reader)
        await uow.commit()
    first, second = await passages(session_factory)
    older = await feedback_on(
        session_factory,
        first,
        age="2 hours",
        suggested="contradicts",
        comment=COMMENT,
        stored=STORED,
    )
    newer = await feedback_on(
        session_factory, second, age="1 hour", suggested=None, comment=None, stored=None
    )
    desk = FeedbackDesk(uow_factory)

    page = await desk.page(moderator, limit=1)
    (case,) = page.items
    assert case.id == older
    assert (case.shown, case.engine, case.engine_version, case.prompt_version) == (
        StanceLabel.SUPPORTS,
        "nli",
        "nli-fictif@1",
        "nli.md@abc123",
    )
    assert (case.suggested, case.comment) == (StanceLabel.CONTRADICTS, COMMENT)
    assert (case.passage_id, case.passage_text, case.visibility) == (
        first.id,
        first.text,
        Visibility.PUBLIC,
    )
    assert (case.statement_id, case.person_name) == (first.statement_id, first.display_name)
    assert case.hypothesis == STORED  # its normalized form, never the reader's own spelling
    assert case.review is None
    assert page.next_cursor is not None

    rest = await desk.page(moderator, cursor=page.next_cursor, limit=1)
    (later,) = rest.items
    assert (later.id, later.suggested, later.comment, later.hypothesis) == (
        newer,
        None,
        None,
        None,  # no search of it is stored any more: the label is still read
    )
    assert rest.next_cursor is None

    with pytest.raises(ModerationRefusedError):
        await desk.page(reader)
