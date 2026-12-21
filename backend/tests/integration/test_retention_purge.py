# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention purge (roadmap R15, docs/legal/retention.md), as the application role.

Client fingerprints are kept 30 days (of searches, notices and requests for a right of reply),
searches 12 months with their summary, feedback on a stance label 12 months. The application
role purges through a function of the owner: it holds no DELETE on the searches nor on the
feedback. Synthetic data, fictional names.
"""

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.retention import purge_expired
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.cli.main import app as cli
from paroles.domain.ids import uuid7
from paroles.settings import get_settings

pytestmark = pytest.mark.integration

FINGERPRINT = "c" * 64
OPEN_STATUSES = ("received", "acknowledged", "in_review")  # neither actioned nor rejected


@pytest.fixture
def person(engine: Engine) -> UUID:
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                "VALUES ('Personne Exemple', 'other', 'curated', 'Q7654321') RETURNING id"
            )
        ).scalar_one()
    return found


def search(engine: Engine, person: UUID, age: str, *, summary: bool = False) -> UUID:
    """A stored search made ``age`` ago (a PostgreSQL interval), opened once more since."""
    search_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO claim_query (id, person_id, hypothesis_raw, hypothesis_norm,"
                " hypothesis_hash, client_fingerprint_hash, created_at)"
                " VALUES (:id, :person, 'h', 'h', 'hash', :client, now() - CAST(:age AS interval))"
            ),
            {"id": search_id, "person": person, "client": FINGERPRINT, "age": age},
        )
        connection.execute(
            text(
                "INSERT INTO claim_stream_opening (claim_query_id, client_fingerprint_hash,"
                " created_at) VALUES (:id, :client, now() - CAST(:age AS interval))"
            ),
            {"id": search_id, "client": FINGERPRINT, "age": age},
        )
        if summary:
            connection.execute(
                text(
                    "INSERT INTO claim_summary (claim_query_id, sentences, passage_ids, engine,"
                    " engine_version, prompt_version, summary_key) VALUES (:id, '[]', '{}',"
                    " 'test', 'scripted@1', 'script@1', :key)"
                ),
                {"id": search_id, "key": search_id.hex},
            )
    return search_id


def feedback(engine: Engine, age: str, *, comment: str = "Avis synthétique.") -> UUID:
    """Feedback sent ``age`` ago on a stance label of the first passage of the sitting."""
    with engine.begin() as connection:
        passage = connection.execute(
            text("SELECT id FROM passage ORDER BY id LIMIT 1")
        ).scalar_one()
        judgment = connection.execute(
            text(
                "INSERT INTO stance_judgment (passage_id, hypothesis_hash, label, engine,"
                " engine_version, prompt_version) VALUES (:passage, :hash, 'supports', 'test',"
                " 'scripted@1', 'script@1') RETURNING id"
            ),
            {"passage": passage, "hash": uuid4().hex * 2},
        ).scalar_one()
        found: UUID = connection.execute(
            text(
                "INSERT INTO stance_feedback (stance_judgment_id, suggested_label, comment,"
                " created_at) VALUES (:judgment, 'contradicts', :comment,"
                " now() - CAST(:age AS interval)) RETURNING id"
            ),
            {"judgment": judgment, "comment": comment, "age": age},
        ).scalar_one()
    return found


def report(
    engine: Engine,
    age: str,
    *,
    status: str = "received",
    closed: str | None = None,
    statement: UUID | None = None,
) -> UUID:
    """A notice received ``age`` ago (a PostgreSQL interval), about ``statement`` if given;
    open, or closed with ``status`` since ``closed`` (an interval too)."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO report (target_type, target_id, statement_id, category, explanation,"
                " good_faith_declared, status, client_fingerprint_hash, created_at, decided_at)"
                " VALUES ('statement', coalesce(:statement, uuidv7()), :statement, 'not_a_quote',"
                " 'Une explication synthétique.', true, :status, :client,"
                " now() - CAST(:age AS interval), now() - CAST(:closed AS interval)) RETURNING id"
            ),
            {
                "statement": statement,
                "status": status,
                "client": FINGERPRINT,
                "age": age,
                "closed": closed,
            },
        ).scalar_one()
    return found


def decision(engine: Engine, report_id: UUID, statement: UUID) -> UUID:
    """The decision of a moderator that answered a notice about ``statement``."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO moderation_action (report_id, target_type, target_id, action,"
                " facts_and_circumstances, legal_or_policy_ground) VALUES (:report, 'statement',"
                " :statement, 'hide', 'Des faits synthétiques.', 'Un fondement synthétique.')"
                " RETURNING id"
            ),
            {"report": report_id, "statement": statement},
        ).scalar_one()
    return found


def ids(engine: Engine, table: str) -> set[UUID]:
    with engine.connect() as connection:
        return set(connection.execute(text(f"SELECT id FROM {table}")).scalars())  # noqa: S608 (a constant)


def reply(
    engine: Engine, person: UUID, age: str, *, status: str = "received", closed: str | None = None
) -> UUID:
    """A request for a right of reply received ``age`` ago, by someone whose identity was
    checked; open, or ``published`` or ``refused`` since ``closed`` (an interval too)."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO right_of_reply (person_id, target_type, target_id, requester_name,"
                " requester_capacity, requester_email_encrypted, identity_check, text, status,"
                " client_fingerprint_hash, received_at, decided_at, published_at,"
                " refusal_reason) VALUES (:person, 'statement', uuidv7(), 'Camille Exemple',"
                " 'person', 'chiffré', CAST(:check AS jsonb), 'Une réponse synthétique.', :status,"
                " :client, now() - CAST(:age AS interval), now() - CAST(:closed AS interval),"
                " CASE WHEN :status = 'published' THEN now() - CAST(:closed AS interval) END,"
                " CASE WHEN :status = 'refused' THEN 'Un motif synthétique.' END) RETURNING id"
            ),
            {
                "person": person,
                "client": FINGERPRINT,
                "age": age,
                "status": status,
                "closed": closed,
                "check": json.dumps({"means": "Un moyen synthétique."}),
            },
        ).scalar_one()
    return found


def requesters(engine: Engine) -> dict[UUID, tuple[Any, ...]]:
    """What each stored request keeps of who asked, and of what is shown once published."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT id, requester_name, requester_email_encrypted IS NOT NULL AS email,"
                " identity_check <> '{}'::jsonb AS checked, text, status FROM right_of_reply"
            )
        )
        return {row.id: tuple(row)[1:] for row in rows}


def kept_fingerprints(engine: Engine, table: str) -> dict[UUID, str | None]:
    """The client fingerprint of each row of ``table`` (a notice or a reply request)."""
    with engine.connect() as connection:
        rows = connection.execute(text(f"SELECT id, client_fingerprint_hash FROM {table}"))  # noqa: S608 (a constant)
        return {row.id: row.client_fingerprint_hash for row in rows}


def feedback_ids(engine: Engine) -> set[UUID]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT id FROM stance_feedback")).scalars())


def fingerprints(engine: Engine) -> dict[UUID, str | None]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id, client_fingerprint_hash FROM claim_query"))
        return {row.id: row.client_fingerprint_hash for row in rows}


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608 (a constant)


async def purge(session_factory: async_sessionmaker[AsyncSession]) -> Any:
    async with session_factory() as session:
        counts = await purge_expired(session)
        await session.commit()
    return counts


async def test_fingerprints_older_than_30_days_are_erased(
    engine: Engine, person: UUID, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    old = search(engine, person, "31 days")
    recent = search(engine, person, "29 days")

    counts = await purge(session_factory)

    assert fingerprints(engine) == {old: None, recent: FINGERPRINT}
    assert count(engine, "claim_stream_opening") == 1  # its fingerprint cannot be erased
    assert (counts.fingerprints_erased, counts.openings_deleted) == (1, 1)
    assert counts.searches_deleted == 0
    again = await purge(session_factory)
    assert (again.searches_deleted, again.fingerprints_erased, again.openings_deleted) == (0, 0, 0)


async def test_searches_older_than_12_months_are_deleted_with_their_summary(
    engine: Engine, person: UUID, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    search(engine, person, "13 months", summary=True)
    kept = search(engine, person, "11 months", summary=True)

    counts = await purge(session_factory)

    assert list(fingerprints(engine)) == [kept]
    assert count(engine, "claim_summary") == 1
    assert counts.searches_deleted == 1


async def test_a_recent_search_is_kept(
    engine: Engine, person: UUID, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    recent = search(engine, person, "1 day", summary=True)

    counts = await purge(session_factory)

    assert fingerprints(engine) == {recent: FINGERPRINT}
    assert (count(engine, "claim_summary"), count(engine, "claim_stream_opening")) == (1, 1)
    assert (counts.searches_deleted, counts.fingerprints_erased, counts.openings_deleted) == (
        0,
        0,
        0,
    )


# S12-B1: feedback may hold free text; it is kept 12 months (docs/legal/retention.md).
async def test_feedback_older_than_12_months_is_deleted(
    engine: Engine, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    feedback(engine, "13 months")
    kept = feedback(engine, "11 months")

    counts = await purge(session_factory)

    assert feedback_ids(engine) == {kept}
    assert counts.feedback_deleted == 1
    assert count(engine, "stance_judgment") == 2  # the labels stay: only the feedback is purged
    assert (await purge(session_factory)).feedback_deleted == 0


# S15-D1: all that is kept of the network address of who sends a notice or asks for a right of
# reply is a keyed hash, and it serves the rate limit only: it goes after 30 days, like a search's.
async def test_report_and_reply_fingerprints_older_than_30_days_are_erased(
    engine: Engine, person: UUID, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    old_report, recent_report = report(engine, "31 days"), report(engine, "29 days")
    old_reply, recent_reply = reply(engine, person, "31 days"), reply(engine, person, "29 days")

    counts = await purge(session_factory)

    # The notices and the requests themselves stay: only the fingerprint goes.
    assert kept_fingerprints(engine, "report") == {old_report: None, recent_report: FINGERPRINT}
    assert kept_fingerprints(engine, "right_of_reply") == {
        old_reply: None,
        recent_reply: FINGERPRINT,
    }
    assert counts.moderation_fingerprints_erased == 2
    assert counts.fingerprints_erased == 0  # the searches are counted apart
    assert (await purge(session_factory)).moderation_fingerprints_erased == 0


# S15-D2: a closed notice holds what its sender wrote and who they are: it goes 3 years after its
# decision. The decision is a legal record of its own: it stays, and no longer names the notice.
async def test_reports_closed_for_more_than_3_years_are_deleted_and_their_decisions_kept(
    engine: Engine, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    with engine.connect() as connection:
        statement = connection.execute(text("SELECT id FROM statement LIMIT 1")).scalar_one()
    statements = count(engine, "statement")
    actioned = report(engine, "4 years", status="actioned", closed="37 months", statement=statement)
    report(engine, "4 years", status="rejected", closed="37 months")
    kept = report(engine, "4 years", status="rejected", closed="35 months", statement=statement)
    answer = decision(engine, actioned, statement)

    counts = await purge(session_factory)

    assert ids(engine, "report") == {kept}
    with engine.connect() as connection:
        decisions = connection.execute(
            text("SELECT id, report_id, target_id FROM moderation_action")
        )
        assert [tuple(row) for row in decisions] == [(answer, None, statement)]
    assert count(engine, "statement") == statements  # the statement it was about is untouched
    assert counts.reports_deleted == 2
    assert (await purge(session_factory)).reports_deleted == 0


# S15, maintainer's decision of 2026-12-10: a closed request goes 3 years after its decision, as a
# notice does. A refused one is deleted. A published one is a public reply, shown next to its
# statement: it stays, and only who asked goes (name, address, how they were checked). An open
# request is still owed an answer: its age never touches it.
async def test_reply_requests_closed_for_more_than_3_years_lose_who_asked(
    engine: Engine, person: UUID, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    reply(engine, person, "4 years", status="refused", closed="37 months")
    refused = reply(engine, person, "4 years", status="refused", closed="35 months")
    old = reply(engine, person, "4 years", status="published", closed="37 months")
    recent = reply(engine, person, "4 years", status="published", closed="35 months")
    waiting = reply(engine, person, "10 years")
    who = ("Camille Exemple", True, True)

    counts = await purge(session_factory)

    assert requesters(engine) == {
        refused: (*who, "Une réponse synthétique.", "refused"),
        old: (None, False, False, "Une réponse synthétique.", "published"),
        recent: (*who, "Une réponse synthétique.", "published"),
        waiting: ("Camille Exemple", True, True, "Une réponse synthétique.", "received"),
    }
    assert (counts.replies_deleted, counts.reply_requesters_erased) == (1, 1)
    again = await purge(session_factory)
    assert (again.replies_deleted, again.reply_requesters_erased) == (0, 0)


# S15-D3: a notice nobody decided is still owed an answer: its age never deletes it. Only its
# status says a notice is closed, whatever dates it holds.
async def test_an_open_report_is_never_purged(
    engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    waiting = {report(engine, "10 years", status=status) for status in OPEN_STATUSES}
    # A date of decision on a notice that is not closed (no code writes this) closes nothing.
    waiting.add(report(engine, "10 years", status="in_review", closed="9 years"))

    counts = await purge(session_factory)

    assert ids(engine, "report") == waiting
    assert counts.reports_deleted == 0
    # Its fingerprint goes after 30 days like any other: the notice needs it no longer.
    assert set(kept_fingerprints(engine, "report").values()) == {None}


# S12-B2: feedback is written once; only the purge (or the end of its label) removes it.
async def test_the_app_role_cannot_change_or_delete_feedback(engine: Engine, sitting: Any) -> None:
    sent = feedback(engine, "1 day")

    for statement in ("DELETE FROM stance_feedback", "UPDATE stance_feedback SET comment = NULL"):
        with engine.begin() as connection, pytest.raises(ProgrammingError, match="permission"):
            connection.execute(text(statement))
    assert feedback_ids(engine) == {sent}


async def test_the_app_role_purges_without_deleting_searches_or_reports_itself(
    engine: Engine, person: UUID
) -> None:
    search(engine, person, "13 months")
    closed = report(engine, "4 years", status="rejected", closed="37 months")

    for statement in (
        "DELETE FROM claim_query",
        "UPDATE claim_query SET client_fingerprint_hash = NULL",
        "DELETE FROM report",  # S15: a notice goes with the purge only, never by the application
        "DELETE FROM right_of_reply",  # neither does a request for a right of reply
    ):
        with engine.begin() as connection, pytest.raises(ProgrammingError, match="permission"):
            connection.execute(text(statement))
    assert ids(engine, "report") == {closed}


async def test_a_dry_run_purge_counts_and_changes_nothing(
    engine: Engine,
    person: UUID,
    sitting: Any,
    commands_use_test_database: pytest.MonkeyPatch,
) -> None:
    search(engine, person, "13 months", summary=True)
    search(engine, person, "31 days")
    feedback(engine, "13 months")
    waiting = report(engine, "31 days")
    asked = reply(engine, person, "31 days")
    report(engine, "4 years", status="rejected", closed="37 months")
    reply(engine, person, "4 years", status="refused", closed="37 months")
    shown = reply(engine, person, "4 years", status="published", closed="37 months")

    dry = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge", "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert (
        "1 searches deleted, 1 fingerprints erased, 1 stream openings deleted,"
        " 1 feedback deleted, 4 fingerprints of reports and reply requests erased,"
        " 1 closed reports deleted, 1 refused reply requests deleted,"
        " 1 senders of published replies erased, 0 sign-in links deleted,"
        " 0 sessions deleted" in dry.output
    )
    assert "dry run" in dry.output
    assert count(engine, "claim_query") == 2
    assert count(engine, "stance_feedback") == 1
    assert count(engine, "report") == 2
    assert count(engine, "right_of_reply") == 3

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])
    assert done.exit_code == 0, done.output
    assert count(engine, "claim_query") == 1
    assert count(engine, "stance_feedback") == 0
    assert kept_fingerprints(engine, "report") == {waiting: None}
    assert kept_fingerprints(engine, "right_of_reply") == {asked: None, shown: None}
    assert requesters(engine)[shown][0] is None


# S15-D: the daily run is followed from its log: the event holds every count the command prints,
# those of the notices and the reply requests too.
async def test_the_purge_logs_every_count_it_prints(
    engine: Engine, person: UUID, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    search(engine, person, "31 days")
    report(engine, "31 days")
    reply(engine, person, "31 days")
    report(engine, "4 years", status="rejected", closed="37 months")
    reply(engine, person, "4 years", status="refused", closed="37 months")
    reply(engine, person, "4 years", status="published", closed="37 months")

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    event = next(json.loads(line) for line in done.output.splitlines() if line.startswith("{"))
    assert {name: event[name] for name in event.keys() - {"timestamp", "level"}} == {
        "event": "retention_purged",
        "dry_run": False,
        "searches_deleted": 0,
        "fingerprints_erased": 1,
        "openings_deleted": 1,
        "feedback_deleted": 0,
        "moderation_fingerprints_erased": 4,
        "reports_deleted": 1,
        "replies_deleted": 1,
        "reply_requesters_erased": 1,
        "login_links_deleted": 0,
        "sessions_deleted": 0,
        "appeals_deleted": 0,
        "evidence_deleted": 0,
        "archives_expired": 0,
        "staged_copies_deleted": 0,
        "kept_copies_deleted": 0,
    }


def test_only_the_application_role_may_run_the_purge(engine: Engine) -> None:
    with engine.connect() as connection:
        public, app = connection.execute(
            text(
                "SELECT has_function_privilege('public', 'purge_expired_client_data()', 'EXECUTE'),"
                " has_function_privilege('paroles_app', 'purge_expired_client_data()', 'EXECUTE')"
            )
        ).one()
        settings = connection.execute(
            text("SELECT proconfig FROM pg_proc WHERE proname = 'purge_expired_client_data'")
        ).scalar_one()

    assert (public, app) == (False, True)
    assert settings == ["search_path=pg_catalog, pg_temp"]


def account(engine: Engine) -> UUID:
    """A fictional person's account (no address: the purge reads none)."""
    with engine.begin() as connection:
        return UUID(
            str(
                connection.execute(
                    text(
                        "INSERT INTO app_user (kind, handle) VALUES ('human', :handle) RETURNING id"
                    ),
                    {"handle": f"lectrice-{uuid4().hex[:8]}"},
                ).scalar_one()
            )
        )


def link(engine: Engine, user: UUID, *, made: str, lasts: str) -> UUID:
    """A login link made ``made`` ago, valid for ``lasts``."""
    with engine.begin() as connection:
        return UUID(
            str(
                connection.execute(
                    text(
                        "INSERT INTO login_link (purpose, token_hash, user_id, email_hash,"
                        " client_fingerprint_hash, created_at, expires_at)"
                        " VALUES ('login', :token, :user, :address, :client,"
                        " now() - CAST(:made AS interval),"
                        " now() - CAST(:made AS interval) + CAST(:lasts AS interval))"
                        " RETURNING id"
                    ),
                    {
                        "token": uuid4().hex * 2,
                        "user": user,
                        "address": "a" * 64,
                        "client": FINGERPRINT,
                        "made": made,
                        "lasts": lasts,
                    },
                ).scalar_one()
            )
        )


def session(
    engine: Engine, user: UUID, *, made: str, lasts: str, revoked: str | None = None
) -> UUID:
    """A session opened ``made`` ago for ``lasts``, revoked ``revoked`` ago if given."""
    with engine.begin() as connection:
        return UUID(
            str(
                connection.execute(
                    text(
                        "INSERT INTO user_session (user_id, token_hash, created_at, expires_at,"
                        " revoked_at) VALUES (:user, :token, now() - CAST(:made AS interval),"
                        " now() - CAST(:made AS interval) + CAST(:lasts AS interval),"
                        " now() - CAST(:revoked AS interval)) RETURNING id"
                    ),
                    {
                        "user": user,
                        "token": uuid4().hex * 2,
                        "made": made,
                        "lasts": lasts,
                        "revoked": revoked,
                    },
                ).scalar_one()
            )
        )


# S19 (ADR-0032, docs/legal/retention.md): a link that can open nothing any more goes the day after
# it expired; a session the day after it ended, by its expiry or by a logout.
async def test_spent_links_and_ended_sessions_are_deleted_the_next_day(
    engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user = account(engine)
    link(engine, user, made="3 days", lasts="15 minutes")
    fresh = link(engine, user, made="5 minutes", lasts="15 minutes")
    expired_today = link(engine, user, made="2 hours", lasts="15 minutes")
    session(engine, user, made="40 days", lasts="30 days")
    session(engine, user, made="5 days", lasts="30 days", revoked="2 days")
    open_ = session(engine, user, made="5 days", lasts="30 days")
    left_today = session(engine, user, made="5 days", lasts="30 days", revoked="2 hours")

    counts = await purge(session_factory)

    assert (counts.login_links_deleted, counts.sessions_deleted) == (1, 2)
    assert ids(engine, "login_link") == {fresh, expired_today}
    assert ids(engine, "user_session") == {open_, left_today}


# --- The private copies of checked pages (S21, ADR-0034 point 9) -------------------------------

DAY_S = 24 * 3600


def page_copy(folder: Path, said: str, *, days: float) -> tuple[str, str]:
    """A kept copy of a fictional page, ``days`` old, as a decision leaves it: its storage key
    and its SHA-256."""
    store = FileSnapshotStore(folder)
    staged = store.stage(f"<p>{said}</p>".encode(), name=f"c-{uuid4().hex[:8]}")
    key = store.keep(staged)
    store.discard(staged)
    aged(folder / key, days)
    return key, staged.sha256


def aged(path: Path, days: float) -> None:
    then = time.time() - days * DAY_S
    os.utime(path, (then, then))


def held(
    engine: Engine,
    user: UUID,
    status: str,
    copy: tuple[str, str],
    captured: str,
    *,
    decided: str | None = None,
) -> UUID:
    """A contribution in ``status`` (decided ``decided`` ago, if given) with the evidence of
    the copy it was held on, read ``captured`` ago (PostgreSQL intervals)."""
    key, sha256 = copy
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO contribution (contributor_id, kind, payload, status, decided_at)"
                " VALUES (:user, 'add_statement', '{}', :status,"
                " now() - CAST(:decided AS interval)) RETURNING id"
            ),
            {"user": user, "status": status, "decided": decided},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO contribution_evidence (contribution_id, storage_key, sha256,"
                " final_url, captured_at) VALUES (:id, :key, :sha256,"
                " 'https://www.journal-fictif.fr/article', now() - CAST(:captured AS interval))"
            ),
            {"id": found, "key": key, "sha256": sha256, "captured": captured},
        )
    return found


def archived(
    engine: Engine,
    copy: tuple[str, str] | None,
    captured: str,
    *,
    provider: str = "internal_snapshot",
) -> UUID:
    """A source with an archive of its page made ``captured`` ago: the copy kept, or a
    Wayback capture (``copy`` None)."""
    key, sha256 = copy or (None, None)
    with engine.begin() as connection:
        source = connection.execute(
            text(
                "INSERT INTO source (kind, canonical_url, origin, layer) VALUES ('press_article',"
                " :url, 'contribution', 'community') RETURNING id"
            ),
            {"url": f"https://www.journal-fictif.fr/{uuid4().hex}"},
        ).scalar_one()
        found: UUID = connection.execute(
            text(
                "INSERT INTO source_archive (source_id, provider, archive_url, storage_key, sha256,"
                " captured_at, status) VALUES (:source, :provider, :url, :key, :sha256,"
                " now() - CAST(:captured AS interval), 'ok') RETURNING id"
            ),
            {
                "source": source,
                "provider": provider,
                "url": None if copy else "https://web.archive.org/web/2025/https://exemple.fr",
                "key": key,
                "sha256": sha256,
                "captured": captured,
            },
        ).scalar_one()
    return found


def archive_statuses(engine: Engine) -> dict[UUID, str]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id, status FROM source_archive")).all()
    return {row.id: row.status for row in rows}


def evidence_of(engine: Engine) -> set[UUID]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT contribution_id FROM contribution_evidence")).all()
    return {row.contribution_id for row in rows}


# S21-D24 (ADR-0034 point 9, docs/legal/retention.md): the purge removes the copies set aside by
# an attempt that never ended and the kept copies nothing refers to, once a day old; the evidence
# of a contribution closed without publication (row, then its file); and every copy older than
# PAROLES_SNAPSHOT_RETENTION_DAYS: its file deleted, its archive marked expired, its evidence
# deleted. A dry run counts and changes nothing.
# S25-a36: the copy of a contribution a moderator refused stays while the refusal can be
# appealed, 6 months from the decision however old the copy (and two days more, S25c), then goes.
async def test_purge_removes_orphan_and_unreferenced_snapshots(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "snapshots"
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(folder))
    user = account(engine)
    copies = {
        name: page_copy(folder, f"Une page fictive : {name}.", days=days)
        for name, days in {
            "held": 10,
            "rejected": 10,
            "rejected_late": 400,
            "rejected_long_ago": 200,
            "auto_rejected": 10,
            "withdrawn": 10,
            "held_long_ago": 400,
            "published": 10,
            "published_long_ago": 400,
            "shared": 400,
            "orphan": 2,
            "just_kept": 0,
        }.items()
    }
    waiting = held(engine, user, "awaiting_review", copies["held"], "10 days")
    for closed in ("auto_rejected", "withdrawn"):
        held(engine, user, closed, copies[closed], "10 days", decided="1 day")
    refused = held(engine, user, "rejected", copies["rejected"], "10 days", decided="1 day")
    refused_late = held(
        engine, user, "rejected", copies["rejected_late"], "400 days", decided="5 months 29 days"
    )
    held(  # S25c: the copy stays two days past the last day to appeal, then goes
        engine, user, "rejected", copies["rejected_long_ago"], "200 days", decided="6 months 3 days"
    )
    held(engine, user, "awaiting_review", copies["held_long_ago"], "400 days")
    current = archived(engine, copies["published"], "10 days")
    expired = archived(engine, copies["published_long_ago"], "400 days")
    # One content kept twice: long ago for a source, lately for another.
    expired_shared = archived(engine, copies["shared"], "400 days")
    sharing = archived(engine, copies["shared"], "5 days")
    wayback = archived(engine, None, "400 days", provider="wayback")
    store = FileSnapshotStore(folder)
    left = store.stage("<p>Une page fictive, laissée de côté.</p>".encode(), name="c-left-1")
    aged(folder / left.storage_key, 2)
    working = store.stage(b"<p>Une page fictive, en cours.</p>", name="c-working-1")
    files = sorted(folder.rglob("*"))

    dry = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge", "--dry-run"])

    assert dry.exit_code == 0, dry.output
    counted = (
        "4 evidence records deleted, 2 page copies expired,"
        " 1 copies set aside deleted, 6 kept page copies deleted"
    )
    assert counted in dry.output
    assert "dry run" in dry.output
    assert sorted(folder.rglob("*")) == files
    assert len(evidence_of(engine)) == 7
    assert set(archive_statuses(engine).values()) == {"ok"}

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    assert counted in done.output
    assert evidence_of(engine) == {waiting, refused, refused_late}
    assert archive_statuses(engine) == {
        current: "ok",
        expired: "expired",
        expired_shared: "expired",
        sharing: "ok",
        wayback: "ok",
    }
    kept = {path.relative_to(folder).as_posix() for path in folder.rglob("*.gz")}
    assert kept == {
        copies["held"][0],
        copies["rejected"][0],
        copies["rejected_late"][0],
        copies["published"][0],
        copies["shared"][0],
        copies["just_kept"][0],
        working.storage_key,
    }


# A purge run by a test never reaches the copies of a developer's own folder (../data/snapshots).
def test_commands_keep_their_copies_in_a_folder_of_the_test(
    commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert get_settings().snapshot_dir.is_relative_to(tmp_path)


# S25 (schema review): a refused contribution without the time of its decision (none is written
# so, but nothing in the schema forbids it) does not keep its copy for ever: its six months
# count from the reading.
async def test_a_refusal_without_its_time_keeps_its_copy_six_months_from_the_reading(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "snapshots"
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(folder))
    user = account(engine)
    late = held(
        engine, user, "rejected", page_copy(folder, "Une page fictive.", days=200), "200 days"
    )
    recent = held(
        engine, user, "rejected", page_copy(folder, "Une autre page.", days=10), "10 days"
    )

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    assert evidence_of(engine) == {recent}
    assert late not in evidence_of(engine)


# --- S25c: appeals, reviews of feedback, and the copies an appeal needs ----------------------


def refused(
    engine: Engine, user: UUID, *, decided: str = "1 day", status: str = "rejected"
) -> UUID:
    """A contribution of ``user`` a moderator refused ``decided`` ago (an interval), held now
    in ``status`` (an appeal reopens it)."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO contribution (contributor_id, kind, payload, status, decided_at)"
                " VALUES (:user, 'add_statement', '{}', :status,"
                " now() - CAST(:decided AS interval)) RETURNING id"
            ),
            {"user": user, "status": status, "decided": decided},
        ).scalar_one()
    return found


def appealed(
    engine: Engine,
    contribution: UUID,
    user: UUID,
    *,
    status: str = "open",
    decided: str | None = None,
) -> UUID:
    """The appeal ``user`` sent against the refusal of ``contribution``: open, or closed with
    ``status`` ``decided`` ago (an interval; an upheld or reversed one has its answer)."""
    with engine.begin() as connection:

        def decision(action: str) -> UUID:
            found: UUID = connection.execute(
                text(
                    "INSERT INTO moderation_action (target_type, target_id, action,"
                    " facts_and_circumstances, legal_or_policy_ground)"
                    " VALUES ('contribution', :contribution, :action, 'Des faits synthétiques.',"
                    " 'Un fondement synthétique.') RETURNING id"
                ),
                {"contribution": contribution, "action": action},
            ).scalar_one()
            return found

        refusal = decision("reject")
        answers = {"upheld": "reject", "reversed": "approve"}
        answer = decision(answers[status]) if status in answers else None
        found: UUID = connection.execute(
            text(
                "INSERT INTO appeal (decision_id, contribution_id, appellant_id, explanation,"
                " status, decided_at, outcome_id) VALUES (:refusal, :contribution, :user,"
                " 'Une explication synthétique.', :status, now() - CAST(:decided AS interval),"
                " :answer) RETURNING id"
            ),
            {
                "refusal": refusal,
                "contribution": contribution,
                "user": user,
                "status": status,
                "decided": decided,
                "answer": answer,
            },
        ).scalar_one()
    return found


# S25c (Q4, critique): an appeal holds its sender's words. A withdrawn one goes at the next run,
# and so do the closed appeals of a deleted account (nothing needs them any more); an answered
# one stays three years after its answer, like the decisions it links; an open one stays.
async def test_withdrawn_appeals_and_those_of_deleted_accounts_go_at_the_next_purge_and_decided_ones_after_three_years(  # noqa: E501
    engine: Engine, owner_engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    alive, gone = account(engine), account(engine)
    with owner_engine.begin() as connection:
        connection.execute(
            text("UPDATE app_user SET deleted_at = now() WHERE id = :id"), {"id": gone}
        )

    def appeal_of(user: UUID, status: str, decided: str | None = None) -> UUID:
        return appealed(engine, refused(engine, user), user, status=status, decided=decided)

    waiting = appeal_of(alive, "open")
    appeal_of(alive, "withdrawn", "1 day")
    answered = appeal_of(alive, "upheld", "35 months")
    appeal_of(alive, "reversed", "37 months")
    appeal_of(gone, "upheld", "1 day")
    appeal_of(gone, "withdrawn", "1 day")

    counts = await purge(session_factory)

    assert ids(engine, "appeal") == {waiting, answered}
    assert counts.appeals_deleted == 4
    assert count(engine, "moderation_action") == 9  # the decisions stay: only the appeals go
    assert (await purge(session_factory)).appeals_deleted == 0


def reviewed(engine: Engine, feedback_id: UUID, reviewer: UUID, outcome: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO stance_feedback_review (feedback_id, outcome, reviewed_by)"
                " VALUES (:feedback, :outcome, :reviewer)"
            ),
            {"feedback": feedback_id, "outcome": outcome, "reviewer": reviewer},
        )


def comments(engine: Engine) -> dict[UUID, str | None]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id, comment FROM stance_feedback"))
        return {row.id: row.comment for row in rows}


# S25c (Q11): a moderator reviews a feedback once, kept for the evaluation or dismissed; the
# review goes with its feedback, at 12 months like it.
async def test_a_feedback_is_reviewed_once_and_its_review_goes_with_it(
    engine: Engine, sitting: Any, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    moderator = account(engine)
    old, recent = feedback(engine, "13 months"), feedback(engine, "1 day")
    reviewed(engine, old, moderator, "kept")
    reviewed(engine, recent, moderator, "dismissed")

    for outcome, constraint in (
        ("kept", "pk_stance_feedback_review"),
        ("unsure", "ck_stance_feedback_review_outcome_enum"),
    ):
        with pytest.raises(IntegrityError, match=constraint):
            reviewed(engine, recent, moderator, outcome)

    await purge(session_factory)

    with engine.connect() as connection:
        left = connection.execute(text("SELECT feedback_id FROM stance_feedback_review")).all()
    assert [row.feedback_id for row in left] == [recent]


# S25c (Q11): « sans suite » erases the comment at once; the application role still changes no
# feedback itself: the owner's function erases only the comment of a dismissed one.
async def test_only_the_comment_of_a_dismissed_feedback_is_erased(
    engine: Engine, sitting: Any
) -> None:
    moderator = account(engine)
    dismissed, kept, waiting = (feedback(engine, "1 day") for _ in range(3))
    reviewed(engine, dismissed, moderator, "dismissed")
    reviewed(engine, kept, moderator, "kept")

    with engine.begin() as connection:
        erased = [
            connection.execute(
                text("SELECT erase_feedback_comment(:id)"), {"id": found}
            ).scalar_one()
            for found in (dismissed, kept, waiting)
        ]

    assert erased == [True, False, False]
    assert comments(engine) == {
        dismissed: None,
        kept: "Avis synthétique.",
        waiting: "Avis synthétique.",
    }


# S25c (critique): a contribution an appeal reopened waits for a moderator again; its copy is
# what the moderator decides on, so the purge keeps it while the appeal is open, however old.
async def test_a_reopened_contribution_keeps_its_copy_while_its_appeal_is_open(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "snapshots"
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(folder))
    user = account(engine)
    reopened = held(
        engine,
        user,
        "awaiting_review",
        page_copy(folder, "Une page fictive.", days=400),
        "400 days",
        decided="1 month",
    )
    appealed(engine, reopened, user)
    forgotten = held(
        engine, user, "awaiting_review", page_copy(folder, "Une autre page.", days=400), "400 days"
    )

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    assert evidence_of(engine) == {reopened}
    assert forgotten not in evidence_of(engine)


# S25c (critique): the last day to appeal is a whole day, at least six months after the
# refusal; the copy stays two days more, so an appeal sent late on that day still finds it.
async def test_a_refused_copy_stays_until_two_days_after_the_last_day_to_appeal(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "snapshots"
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(folder))
    user = account(engine)
    on_its_last_day = held(
        engine,
        user,
        "rejected",
        page_copy(folder, "Une page fictive.", days=200),
        "200 days",
        decided="6 months 1 day",
    )
    held(
        engine,
        user,
        "rejected",
        page_copy(folder, "Une autre page.", days=200),
        "200 days",
        decided="6 months 3 days",
    )

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    assert evidence_of(engine) == {on_its_last_day}


# S25c: a refusal upheld on appeal is final; its copy has no use left and goes at the next run.
async def test_the_copy_of_a_refusal_upheld_on_appeal_goes_at_the_next_purge(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "snapshots"
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(folder))
    user = account(engine)
    final = held(
        engine,
        user,
        "rejected",
        page_copy(folder, "Une page fictive.", days=20),
        "20 days",
        decided="1 day",
    )
    appealed(engine, final, user, status="upheld", decided="1 day")
    appealable = held(
        engine,
        user,
        "rejected",
        page_copy(folder, "Une autre page.", days=20),
        "20 days",
        decided="1 day",
    )

    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "purge"])

    assert done.exit_code == 0, done.output
    assert evidence_of(engine) == {appealable}


# S25c (critique): a decision on a statement locks all its open notices in the order of their
# ids; the purge erases old fingerprints of notices in that order too. In the order of the table
# it could hold the second while the decision, holding the first, waits for it.
async def test_the_purge_and_a_decision_lock_reports_in_one_order(
    engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    statement = uuid7()
    first, second = sorted([uuid7(), uuid7()])
    with engine.begin() as connection:
        for found in (second, first):  # stored the other way round
            connection.execute(
                text(
                    "INSERT INTO report (id, target_type, target_id, category, explanation,"
                    " good_faith_declared, status, client_fingerprint_hash, created_at)"
                    " VALUES (:id, 'statement', :statement, 'not_a_quote',"
                    " 'Une explication synthétique.', true, 'received', :client,"
                    " now() - interval '31 days')"
                ),
                {"id": found, "statement": statement, "client": FINGERPRINT},
            )

    async def deciding() -> None:
        async with session_factory() as session:
            await session.execute(
                text("SELECT id FROM report WHERE target_id = :statement ORDER BY id FOR UPDATE"),
                {"statement": statement},
            )
            await asyncio.sleep(0.3)  # the purge waits meanwhile, holding nothing
            await session.commit()

    async with session_factory() as holder:
        await holder.execute(text("SELECT id FROM report WHERE id = :id FOR UPDATE"), {"id": first})
        decision = asyncio.create_task(deciding())
        await asyncio.sleep(0.3)  # the decision waits for the first notice
        purging = asyncio.create_task(purge(session_factory))
        await asyncio.sleep(0.3)  # the purge takes what it can before it waits
        await holder.rollback()

    await asyncio.wait_for(asyncio.gather(decision, purging), timeout=30)
    assert set(kept_fingerprints(engine, "report").values()) == {None}
