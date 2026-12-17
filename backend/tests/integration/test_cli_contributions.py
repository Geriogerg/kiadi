# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles contributions work` (roadmap S21, ADR-0034 point 1): the worker that checks the
contributions S20 leaves waiting, as `make worker` and the compose service run it.

No network: the contributions here are never read as pages (a video, an address of X), and the
page fetcher is replaced by one that fails the test if it is ever asked. Fictional persons,
accounts and addresses; invented words only. The command runs in a thread (it starts its own
event loop), or as a process for its signals.
"""

import asyncio
import os
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from typer.testing import CliRunner

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.application.contributions import Contributions
from paroles.application.seed import seed_bot_users
from paroles.cli.main import app as cli
from paroles.domain.contribution_entry import MediaSpan, StatementProposal
from paroles.domain.entities import AppUser, Person
from paroles.domain.enums import DataLayer, PersonKind, SourceKind, UserKind
from paroles.domain.ids import PersonId, UserId, uuid7
from paroles.ports.repositories import ChangeContext

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
PUBLISHERS = """\
publishers:
  - {domain: journal-fictif.fr, name: Journal fictif, kind: media, trust_tier: identified_media}
"""


class NoNetwork:
    """Stands for the page fetcher: no test of the command reaches the network."""

    async def fetch(self, url: str) -> Any:
        raise AssertionError("the command asked for a page")

    async def aclose(self) -> None:
        return None


async def invoke(*args: str) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, list(args))


@pytest.fixture
def folders(commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The registry the command reads and the folder of its copies, both of the test."""
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(PUBLISHERS, encoding="utf-8")
    commands_use_test_database.setenv("PAROLES_REGISTRY_DIR", str(registry))
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    commands_use_test_database.setattr(
        "paroles.cli.contributions.guarded_fetcher", lambda *_args, **_kw: NoNetwork()
    )
    return tmp_path


async def waiting(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, Any]:
    """A person, an account, and two of its contributions waiting for their checks: words in a
    video, and a page of X that is no tweet."""
    await seed_bot_users(SqlUnitOfWork(session_factory), lambda: NOW)
    person = Person(
        id=PersonId(uuid7()),
        display_name="Camille Fictive",
        kind=PersonKind.POLITICIAN,
        layer=DataLayer.CURATED,
        wikidata_qid="Q999999901",
    )
    account = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="camille-temoin", created_at=NOW
    )
    async with SqlUnitOfWork(session_factory) as uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        await uow.persons.add(person, ChangeContext(author_id=registry.id, reason="test"))
        await uow.users.add(account)
        await uow.commit()
    contributions = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000)
    said = "Ces mots sont inventés pour le test de la commande."
    video = await contributions.submit(
        account,
        person_id=person.id,
        proposal=StatementProposal(
            text=said,
            language="fr",
            source_url="https://videos-fictives.fr/emission/42",
            source_kind=SourceKind.VIDEO,
            timestamp=MediaSpan(61_000, 75_000),
        ),
    )
    profile = await contributions.submit(
        account,
        person_id=person.id,
        proposal=StatementProposal(
            text=said,
            language="fr",
            source_url="https://x.com/compte_fictif",
            source_kind=SourceKind.PRESS_ARTICLE,
        ),
    )
    return {"video": video.contribution.id, "profile": profile.contribution.id}


async def statuses(session_factory: async_sessionmaker[AsyncSession]) -> dict[Any, str]:
    async with session_factory() as session:
        found = await session.execute(text("SELECT id, status FROM contribution"))
        return {row.id: row.status for row in found}


# S21-D25: `paroles contributions work --once` decides every contribution due now, says how many
# and what became of them, then stops.
async def test_work_once_decides_the_waiting_contributions(
    folders: Path, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    sent = await waiting(session_factory)

    result = await invoke("contributions", "work", "--once")
    again = await invoke("contributions", "work", "--once")

    assert result.exit_code == 0, result.output
    assert "2 contributions checked: 1 auto_rejected, 1 awaiting_review." in result.stdout
    assert await statuses(session_factory) == {
        sent["video"]: "awaiting_review",
        sent["profile"]: "auto_rejected",
    }
    assert again.exit_code == 0, again.output
    assert "No contribution to check." in again.stdout
    assert "camille" not in result.output


async def line_with(process: asyncio.subprocess.Process, word: bytes) -> bytes:
    """The first line the process writes that holds ``word``."""
    assert process.stdout is not None
    while word not in (line := await process.stdout.readline()):
        assert line, "the process ended first"
    return line


# S21 (ADR-0034 point 1): without --once the worker runs until it is asked to stop; SIGTERM (as
# `docker compose stop` sends it) stops it cleanly, with nothing left half done.
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
async def test_work_stops_cleanly_on_sigterm(
    folders: Path, migrated_url: str, app_url: str
) -> None:
    environment = os.environ | {
        "PAROLES_DATABASE_URL": migrated_url,
        "PAROLES_APP_DATABASE_URL": app_url,
        "PAROLES_REGISTRY_DIR": str(folders / "registry"),
        "PAROLES_SNAPSHOT_DIR": str(folders / "snapshots"),
    }
    command = [str(Path(sys.executable).with_name("paroles")), "contributions", "work"]
    worker = await asyncio.create_subprocess_exec(
        *command,
        "--interval",
        "0.2",
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    started = await asyncio.wait_for(line_with(worker, b"worker_started"), timeout=60)

    worker.send_signal(signal.SIGTERM)
    output, _ = await asyncio.wait_for(worker.communicate(), timeout=30)

    assert b"worker_started" in started
    assert worker.returncode == 0, output.decode()
    assert b"worker_stopped" in output
    assert b"Traceback" not in output
