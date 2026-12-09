# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a database error leaves in the logs (roadmap R14, review finding M-13).

As the application role, through the application's own engine. Synthetic text only.
"""

from uuid import uuid4

import pytest
import structlog
from sqlalchemy import text

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.domain.claims import ClaimQuery, LlmSystem, MethodVersion
from paroles.domain.enums import StanceLabel
from paroles.domain.hypothesis import hypothesis_hash, normalize_hypothesis
from paroles.domain.ids import ClaimQueryId, PersonId
from paroles.domain.search import SearchFilters
from paroles.logging import configure_logging
from paroles.settings import Settings

pytestmark = pytest.mark.integration

# ASCII on purpose: the JSON logs escape accented letters, which would hide a leak.
HYPOTHESIS = "Hypothese temoin qui ne doit jamais apparaitre dans un journal"
FINGERPRINT = "f0" * 32


def claim_query(person: PersonId) -> ClaimQuery:
    return ClaimQuery(
        id=ClaimQueryId(uuid4()),
        person_id=person,
        hypothesis_raw=HYPOTHESIS,
        hypothesis_norm=normalize_hypothesis(HYPOTHESIS),
        hypothesis_hash=hypothesis_hash(HYPOTHESIS),
        filters=SearchFilters(),
        passage_ids=(),
        method=MethodVersion(
            embedder="test/hashing@1",
            reranker=None,
            passages=20,
            stance=LlmSystem("test", "scripted@1", "script@1"),
            min_confidence=None,
            conclusion_minimum=3,
            summary=None,
        ),
        client_fingerprint_hash=FINGERPRINT,
    )


async def test_a_failing_insert_does_not_log_the_hypothesis(
    app_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = create_engine(Settings(database_url=app_url, app_database_url=app_url))
    configure_logging("INFO")
    search = claim_query(PersonId(uuid4()))  # no such person: the insert fails
    capsys.readouterr()

    try:
        async with SqlUnitOfWork(create_session_factory(engine)) as uow:
            await uow.claim_queries.add(search)
    except Exception:
        structlog.get_logger("test").exception("request_failed")
    finally:
        await engine.dispose()

    logged = capsys.readouterr().out
    assert "request_failed" in logged
    assert "ForeignKeyViolation" in logged
    assert HYPOTHESIS.casefold() not in logged.casefold()
    assert FINGERPRINT not in logged


# R14: PostgreSQL's DETAIL of a refused row (NOT NULL, CHECK) quotes the whole row.
async def test_a_refused_row_is_not_quoted_in_the_logs(
    app_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = create_engine(Settings(database_url=app_url, app_database_url=app_url))
    configure_logging("INFO")
    capsys.readouterr()

    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO claim_query (id, person_id, hypothesis_raw, hypothesis_norm,"
                    " hypothesis_hash, method_version, filters, client_fingerprint_hash)"
                    " VALUES (:id, NULL, :hypothesis, :hypothesis, :hash, '{}', '{}', :client)"
                ),
                {
                    "id": uuid4(),
                    "hypothesis": HYPOTHESIS,
                    "hash": hypothesis_hash(HYPOTHESIS),
                    "client": FINGERPRINT,
                },
            )
    except Exception:
        structlog.get_logger("test").exception("request_failed")
    finally:
        await engine.dispose()

    logged = capsys.readouterr().out
    assert "NotNullViolation" in logged
    assert 'null value in column \\"person_id\\"' in logged  # what failed is still said
    assert HYPOTHESIS.casefold() not in logged.casefold(), logged[:3000]
    assert FINGERPRINT not in logged


# S12: a reader's comment on a stance label is free text; a failing insert must not log it.
async def test_a_failing_feedback_does_not_log_the_comment(
    app_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    comment = "Commentaire temoin qui ne doit jamais apparaitre dans un journal"
    engine = create_engine(Settings(database_url=app_url, app_database_url=app_url))
    configure_logging("INFO")
    capsys.readouterr()

    try:
        async with SqlUnitOfWork(create_session_factory(engine)) as uow:
            # No such label: the insert fails on its foreign key.
            await uow.stance_feedback.add(uuid4(), StanceLabel.NUANCED, comment)
    except Exception:
        structlog.get_logger("test").exception("request_failed")
    finally:
        await engine.dispose()

    logged = capsys.readouterr().out
    assert "ForeignKeyViolation" in logged
    assert comment.casefold() not in logged.casefold()
