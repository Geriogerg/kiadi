# SPDX-License-Identifier: AGPL-3.0-or-later
"""Changing the key that encrypts e-mail addresses without losing those already stored
(roadmap S16, follow-up of S15): ``paroles ops rotate-pii-key``. Keys made here, a fictional
address, synthetic rows."""

import asyncio
import json
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.cli.main import app as cli
from paroles.domain.errors import PiiCipherError

pytestmark = pytest.mark.integration

EMAIL = "camille@example.org"


def new_key() -> str:
    return Fernet.generate_key().decode("ascii")


def report(engine: Engine, stored: bytes | None) -> UUID:
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO report (target_type, target_id, category, explanation,"
                " good_faith_declared, status, reporter_email_encrypted) VALUES ('statement',"
                " uuidv7(), 'not_a_quote', 'Une explication synthétique.', true, 'received',"
                " :stored) RETURNING id"
            ),
            {"stored": stored},
        ).scalar_one()
    return found


def reply(engine: Engine, stored: bytes) -> UUID:
    with engine.begin() as connection:
        person = connection.execute(
            text(
                "INSERT INTO person (display_name, kind, layer, wikidata_qid) "
                "VALUES ('Personne Exemple', 'other', 'curated', 'Q7654321') RETURNING id"
            )
        ).scalar_one()
        found: UUID = connection.execute(
            text(
                "INSERT INTO right_of_reply (person_id, target_type, target_id, requester_name,"
                " requester_capacity, requester_email_encrypted, text, status) VALUES (:person,"
                " 'statement', uuidv7(), 'Camille Exemple', 'person', :stored,"
                " 'Une réponse synthétique.', 'received') RETURNING id"
            ),
            {"person": person, "stored": stored},
        ).scalar_one()
    return found


def stored(engine: Engine, table: str, column: str) -> dict[UUID, bytes | None]:
    with engine.begin() as connection:
        rows = connection.execute(text(f"SELECT id, {column} FROM {table}"))  # noqa: S608 (constants)
        return {row[0]: None if row[1] is None else bytes(row[1]) for row in rows}


async def rotate(*options: str) -> tuple[int, str]:
    """The exit code of the command and what it says, without the events it logs."""
    done = await asyncio.to_thread(CliRunner().invoke, cli, ["ops", "rotate-pii-key", *options])
    said = [line for line in done.output.splitlines(keepends=True) if not line.startswith("{")]
    return done.exit_code, "".join(said)


# S16-H2
async def test_rotate_pii_key_rewrites_every_stored_address_under_the_current_key(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    old, current = new_key(), new_key()
    env = commands_use_test_database
    env.setenv("PAROLES_PII_KEY", current)
    env.setenv("PAROLES_PII_OLD_KEYS", json.dumps([old]))
    under_old = report(engine, FernetCipher(old).encrypt(EMAIL))
    under_current = report(engine, FernetCipher(current).encrypt(EMAIL))
    anonymous = report(engine, None)
    asked = reply(engine, FernetCipher(old).encrypt(EMAIL))
    before = stored(engine, "report", "reporter_email_encrypted")

    dry = await rotate("--dry-run")

    assert dry == (
        0,
        "2 addresses to rewrite under the current key, 1 already under it, 0 unreadable"
        " (dry run: nothing changed)\n",
    )
    assert stored(engine, "report", "reporter_email_encrypted") == before

    done = await rotate()

    assert done == (
        0,
        "2 addresses rewritten under the current key, 1 already under it, 0 unreadable\n",
    )
    reports = stored(engine, "report", "reporter_email_encrypted")
    replies = stored(engine, "right_of_reply", "requester_email_encrypted")
    # The current key alone reads them now: the old one can be forgotten.
    alone = FernetCipher(current)
    for rewritten in (reports[under_old], replies[asked]):
        assert rewritten is not None
        assert alone.decrypt(rewritten) == EMAIL
    assert reports[under_current] == before[under_current]
    assert reports[anonymous] is None
    assert await rotate() == (
        0,
        "0 addresses rewritten under the current key, 3 already under it, 0 unreadable\n",
    )
    with engine.begin() as connection:
        recorded = connection.execute(
            text("SELECT details FROM audit_event WHERE action = 'pii_key_rotated'")
        ).scalars()
        assert list(recorded) == [{"rewritten": 2, "current": 1, "unreadable": 0}]


# S16-H2: an address no key of the server reads is left as it is, and the command says so.
async def test_an_address_no_key_reads_is_counted_and_left(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    old, current, lost = new_key(), new_key(), new_key()
    env = commands_use_test_database
    env.setenv("PAROLES_PII_KEY", current)
    env.setenv("PAROLES_PII_OLD_KEYS", json.dumps([old]))
    report(engine, FernetCipher(old).encrypt(EMAIL))
    unreadable = report(engine, FernetCipher(lost).encrypt(EMAIL))
    before = stored(engine, "report", "reporter_email_encrypted")

    code, output = await rotate()

    assert code == 1
    assert "1 addresses rewritten under the current key, 0 already under it, 1 unreadable" in output
    after = stored(engine, "report", "reporter_email_encrypted")
    assert after[unreadable] == before[unreadable]
    with pytest.raises(PiiCipherError):
        FernetCipher(current, old_keys=[old]).decrypt(after[unreadable] or b"")
    for secret in (EMAIL, old, current, lost):
        assert secret not in output


# Review of S16: the dry run locked every row it read, as the real run must.
async def test_a_dry_run_does_not_wait_for_a_decision_in_progress(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    old, current = new_key(), new_key()
    env = commands_use_test_database
    env.setenv("PAROLES_PII_KEY", current)
    env.setenv("PAROLES_PII_OLD_KEYS", json.dumps([old]))
    noticed = report(engine, FernetCipher(old).encrypt(EMAIL))

    with engine.connect() as moderator:  # a moderator is deciding on the notice: its row is held
        moderator.execute(text("SELECT id FROM report WHERE id = :id FOR UPDATE"), {"id": noticed})
        code, output = await asyncio.wait_for(rotate("--dry-run"), timeout=5)

    assert code == 0
    assert "1 addresses to rewrite under the current key" in output


async def test_rotating_needs_the_key(commands_use_test_database: pytest.MonkeyPatch) -> None:
    commands_use_test_database.delenv("PAROLES_PII_KEY", raising=False)

    code, output = await rotate()

    assert code == 1
    assert "PAROLES_PII_KEY" in output


def account(engine: Engine, stored: bytes) -> UUID:
    """A fictional person's account with its encrypted address (S19)."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO app_user (kind, handle, email_hash, email_encrypted)"
                " VALUES ('human', 'camille-exemple', :hashed, :stored) RETURNING id"
            ),
            {"hashed": "a" * 64, "stored": stored},
        ).scalar_one()
    return found


# S19 (ADR-0032): the addresses of accounts are encrypted with the same key. Without this, emptying
# PAROLES_PII_OLD_KEYS after a rotation would leave every account without an address to mail.
async def test_rotate_pii_key_rewrites_the_addresses_of_accounts_too(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    old, current = new_key(), new_key()
    env = commands_use_test_database
    env.setenv("PAROLES_PII_KEY", current)
    env.setenv("PAROLES_PII_OLD_KEYS", json.dumps([old]))
    user = account(engine, FernetCipher(old).encrypt(EMAIL))

    code, said = await rotate()

    assert code == 0, said
    rewritten = stored(engine, "app_user", "email_encrypted")[user]
    assert rewritten is not None
    assert FernetCipher(current).decrypt(rewritten) == EMAIL
    with pytest.raises(PiiCipherError):
        FernetCipher(old).decrypt(rewritten)


# The change of the key locks the addresses it rewrites, not the accounts: a session opened
# meanwhile (its row points at the account) does not wait for it, and the two never deadlock
# with an opening that holds its link (review of S19).
async def test_rotating_the_key_does_not_hold_up_a_session_being_opened(
    engine: Engine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user = account(engine, FernetCipher(new_key()).encrypt(EMAIL))
    async with SqlUnitOfWork(session_factory) as rotation:
        assert await rotation.users.encrypted_addresses(lock=True)  # held until it commits
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL lock_timeout = '2s'"))
            connection.execute(
                text(
                    "INSERT INTO user_session (user_id, token_hash, created_at, expires_at)"
                    " VALUES (:user, :token, now(), now() + interval '1 hour')"
                ),
                {"user": user, "token": "c" * 64},
            )


def sign_up_link(engine: Engine, stored: bytes) -> UUID:
    """A sign-up waiting for its link to be opened: it holds the encrypted address (S19)."""
    with engine.begin() as connection:
        found: UUID = connection.execute(
            text(
                "INSERT INTO login_link (purpose, token_hash, email_hash, email_encrypted,"
                " handle, terms_version, created_at, expires_at)"
                " VALUES ('sign_up', :token, :hashed, :stored, 'camille-exemple', '2026-12-16',"
                " now(), now() + interval '15 minutes') RETURNING id"
            ),
            {"token": "b" * 64, "hashed": "a" * 64, "stored": stored},
        ).scalar_one()
    return found


# S19 (ADR-0032): a sign-up holds its address until its link is opened, then the account takes
# it as stored. Left under a former key, it would become the account's address, unreadable once
# that key is forgotten.
async def test_rotate_pii_key_rewrites_the_address_of_a_waiting_sign_up(
    engine: Engine, commands_use_test_database: pytest.MonkeyPatch
) -> None:
    old, current = new_key(), new_key()
    env = commands_use_test_database
    env.setenv("PAROLES_PII_KEY", current)
    env.setenv("PAROLES_PII_OLD_KEYS", json.dumps([old]))
    link = sign_up_link(engine, FernetCipher(old).encrypt(EMAIL))

    code, said = await rotate()

    assert code == 0, said
    rewritten = stored(engine, "login_link", "email_encrypted")[link]
    assert rewritten is not None
    assert FernetCipher(current).decrypt(rewritten) == EMAIL
