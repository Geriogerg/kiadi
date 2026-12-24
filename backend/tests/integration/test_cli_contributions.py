# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles contributions work` (roadmap S21, ADR-0034 point 1): the worker that checks the
contributions S20 leaves waiting, as `make worker` and the compose service run it.

No network: the contributions here are never read as pages (a video, an address of X), the page
fetcher is replaced by one that fails the test if it is ever asked, and the reader of tweets
(oEmbed) by one that answers as set up. Fictional persons, accounts, addresses and tweets;
invented words only. The command runs in a thread (it starts its own event loop), or as a
process for its signals.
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
from paroles.application.import_batches import ImportBatches
from paroles.application.seed import seed_bot_users
from paroles.cli.main import app as cli
from paroles.domain.accounts import IMPORTER_ROLE, TERMS_VERSION
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.entities import AppUser, Person
from paroles.domain.entry_format import EntryV1, Licence
from paroles.domain.enums import DataLayer, PersonKind, SourceKind, UserKind
from paroles.domain.ids import PersonId, UserId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.recordings import MediaSpan
from paroles.ports.fetch import FetchedPage
from paroles.ports.repositories import ChangeContext
from paroles.ports.tweets import Tweet, TweetUnavailable
from paroles.settings import Settings

from .conftest import sent_before_s21
from .test_verify_contributions import article, received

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


class Oembed:
    """Stands for the oEmbed reader of the command: X shows no tweet; remembers the settings it
    was built from, every address it was asked for, and that it was closed."""

    def __init__(self) -> None:
        self.settings: list[Settings] = []
        self.calls: list[str] = []
        self.closed = False

    def __call__(self, settings: Settings, **_kw: Any) -> "Oembed":
        self.settings.append(settings)
        return self

    async def read(self, tweet_url: str) -> Tweet | TweetUnavailable:
        self.calls.append(tweet_url)
        return TweetUnavailable("not_found")

    async def aclose(self) -> None:
        self.closed = True


async def invoke(*args: str) -> Result:
    return await asyncio.to_thread(CliRunner().invoke, cli, list(args))


@pytest.fixture
def oembed() -> Oembed:
    return Oembed()


@pytest.fixture
def folders(commands_use_test_database: pytest.MonkeyPatch, tmp_path: Path, oembed: Oembed) -> Path:
    """The registry the command reads and the folder of its copies, both of the test."""
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(PUBLISHERS, encoding="utf-8")
    commands_use_test_database.setenv("PAROLES_REGISTRY_DIR", str(registry))
    commands_use_test_database.setenv("PAROLES_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    commands_use_test_database.setattr(
        "paroles.cli.contributions.guarded_fetcher", lambda *_args, **_kw: NoNetwork()
    )
    commands_use_test_database.setattr("paroles.cli.contributions.x_oembed_reader", oembed)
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
        await uow.terms.accept(account.id, TERMS_VERSION, at=NOW)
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
    profile = await sent_before_s21(
        session_factory, account, person, "https://x.com/compte_fictif", said=said, at=NOW
    )
    return {"video": video.contribution.id, "profile": profile}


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


# S21 (ADR-0034 points 1 and 14): the command reads a tweet through the oEmbed reader of its
# settings, never as a page, and closes it at the end; a tweet X does not show waits for a
# moderator.
async def test_work_once_reads_a_tweet_through_oembed(
    folders: Path, oembed: Oembed, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    sent = await waiting(session_factory)
    tweet_url = "https://x.com/compte_fictif/status/1890000000000000001"
    async with SqlUnitOfWork(session_factory) as uow:
        account = await uow.users.get_by_handle("camille-temoin")
        person = await uow.persons.get_by_wikidata_qid("Q999999901")
    assert account is not None
    assert person is not None
    contributions = Contributions(lambda: SqlUnitOfWork(session_factory), max_quote_chars=3000)
    posted = await contributions.submit(
        account,
        person_id=person.id,
        proposal=StatementProposal(
            text="Ces mots sont inventés pour un tweet fictif du test.",
            language="fr",
            source_url=tweet_url,
            source_kind=SourceKind.SOCIAL_POST,
        ),
    )

    result = await invoke("contributions", "work", "--once")

    assert result.exit_code == 0, result.output
    assert "3 contributions checked: 1 auto_rejected, 2 awaiting_review." in result.stdout
    assert (await statuses(session_factory))[posted.contribution.id] == "awaiting_review"
    assert sent["video"] != posted.contribution.id
    assert oembed.calls == [tweet_url]
    assert len(oembed.settings) == 1
    assert oembed.closed


class Pages:
    """Stands for the page fetcher: articles of the fictional newspaper, each with its words;
    remembers every address it was asked for."""

    def __init__(self, said: dict[str, str]) -> None:
        self.said = said
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchedPage:
        self.calls.append(url)
        return received(url, article(self.said[url]))

    async def aclose(self) -> None:
        return None


def an_entry(url: str, said: str) -> EntryV1:
    return EntryV1.model_validate(
        {
            "format": "paroles.statement/1",
            "person": {"wikidata_qid": "Q999999901"},
            "text": said,
            "language": "fr",
            "source": {"url": url, "kind": "press_article", "license": "cc-by-4.0"},
            "attribution": {"method": "manual"},
            "provenance": {
                "adapter": "tableur-fictif",
                "adapter_version": "1",
                "retrieved_at": "2026-12-16T10:00:00+00:00",
            },
        }
    )


# S37 (ADR-0037): the same command checks the sample of each batch of entries that waits, a
# line per claim, then sends the batch to a moderator; it says what it did.
async def test_work_once_samples_the_waiting_batches(
    folders: Path,
    commands_use_test_database: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await waiting(session_factory)
    async with SqlUnitOfWork(session_factory) as uow:
        account = await uow.users.get_by_handle("camille-temoin")
        assert account is not None
        await uow.users.set_roles(account.id, (IMPORTER_ROLE,))
        await uow.commit()
        account = await uow.users.get(account.id)
    assert account is not None
    said = {
        f"https://journal-fictif.fr/article-{n}": f"Nous ouvrirons {n} classes de plus au canton."
        for n in (1, 2)
    }
    batch = await ImportBatches(
        lambda: SqlUnitOfWork(session_factory),
        publishers=RegisteredPublishers(()),
        max_quote_chars=3000,
        max_entries=5000,
        clock=lambda: NOW,
    ).upload(
        account,
        licence=Licence.CC_BY_4_0,
        lines=[(n, an_entry(url, words)) for n, (url, words) in enumerate(said.items(), 1)],
    )
    pages = Pages(said)
    commands_use_test_database.setattr(
        "paroles.cli.contributions.guarded_fetcher", lambda *_args, **_kw: pages
    )

    result = await invoke("contributions", "work", "--once")

    assert result.exit_code == 0, result.output
    assert "2 contributions checked: 1 auto_rejected, 1 awaiting_review." in result.stdout
    assert "Batches: 2 lines checked, 1 sent to review." in result.stdout
    assert sorted(pages.calls) == sorted(said)
    assert (await statuses(session_factory))[batch.contribution.id] == "awaiting_review"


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
