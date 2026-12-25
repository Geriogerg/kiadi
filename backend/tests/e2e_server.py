# SPDX-License-Identifier: AGPL-3.0-or-later
"""A whole API for the end-to-end tests of the web app (roadmap S12 to S15).

A real PostgreSQL in a container with every migration, the fictional sitting of
``tests/fixtures/search`` (speakers "Personne A" and "Personne B", synthetic text), and fakes in
place of the models: the hashing embedder and a scripted stance classifier. As in the MVP
(ADR-0030), no summary is written. No model is loaded, nothing is paid, nothing leaves the
machine: the mailer keeps the messages it is given and sends none.

Playwright starts it (``frontend/playwright.config.ts``)::

    uv run python tests/e2e_server.py --port 8010 --origin http://127.0.0.1:3010

What the script decides, so that the pages have something of each kind to show:

- the passages of "Personne A" get, in turn, "pour", "pour", "contre", "nuancé" and "hors
  sujet", with their first sentence as the evidence;
- every passage of "Personne B" is "pour": a search about them leaves the "Contre" column empty;
- the first statement of the sitting was corrected once (one word), so that its page shows a
  history of two versions with a difference;
- the source of the sitting has an archived copy (an address of the Wayback Machine that no
  test follows);
- the statements are dated five days apart, the first of the sitting the latest, and one in
  twenty has no date: the profile of a person has years, pages and a period to filter (S14);
- the passages carry the themes of the synthetic taxonomy of ``tests/fixtures/topics``, given
  by similarity with the hashing embedder (S14);
- the forms record what they are sent: e-mail addresses are encrypted with a key made when the
  server starts, and lost when it stops (S15);
- the first statement of the sitting has one published reply, asked for in the name of its
  fictional speaker, checked and published by a moderator account made for the test (S15);
- "Personne A" has two accounts on X, with invented handles (S21): one the maintainer checked,
  one only Wikidata gives, as ``registry sync`` writes them;
- accounts work (S19): the key their addresses are found by is made when the server starts, and
  the sign-in link of the last mail sent to an address is at ``GET /__e2e/outbox?to=…``, as a
  person reads their mail. That route exists in this script only, never in ``create_app``;
- contributions are checked (S24): a fictional newspaper, registered as a medium, serves under
  ``/e2e/cite/<any>`` an article that quotes ``QUOTED`` between quotation marks, and under
  ``/e2e/resume/<any>`` one that has ``UNQUOTED`` outside them; any other address is not found.
  ``POST /__e2e/work`` runs the worker of the checks once, as ``make worker`` would. A test
  gives each proposal an address of its own: the same words on a new source are never a
  duplicate, and the database outlives a run. That route exists in this script only too;
- held contributions are decided on the site (S25): the moderator account signs in with
  ``MODERATOR_EMAIL`` (a fictional address); the moderation reads the copies the worker kept
  and a registry of publishers written for this run, the fictional newspaper only;
- proposed persons are decided on the site too (S25): Wikidata is never asked; every item is a
  fictional human named ``Élue fictive <QID>`` (``AnyHumanDirectory``), so a test draws a QID of
  its own and proposes that name;
- files of entries are uploaded and decided on the site (S37): ``POST /__e2e/importer?handle=…``
  gives an account the importer's role, as ``paroles admin add-importer`` does, and
  ``POST /__e2e/work`` also checks the sample of each batch that waits, on the same pages of the
  fictional newspaper. That route exists in this script only too;
- the entries an import held are decided on the site (S35b): ``POST /__e2e/import?words=…``
  imports one speech of "Personne B" from a publisher the registry does not know, as
  ``paroles import`` would; the import holds it. That route exists in this script only too.
"""

import argparse
import asyncio
import importlib.util
import secrets
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID

import uvicorn
from alembic import command
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from paroles.adapters.crypto import FernetCipher
from paroles.adapters.db.models import SourceArchiveRow
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.ml.centroid_topics import CentroidTopicAssigner
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.sources.registry_files import PUBLISHERS_FILE, load_topics
from paroles.adapters.web.extraction import InProcessReader
from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.application.add_moderator import add_moderator, seal_address
from paroles.application.assign_topics import AssignTopics
from paroles.application.embed_passages import EmbedPassages
from paroles.application.entry_writer import EntryWriter
from paroles.application.handle_reply import HandleReply
from paroles.application.import_statements import ImportStatements
from paroles.application.importer_role import grant_importer
from paroles.application.label_topics import LabelTopics
from paroles.application.request_reply import RequestReply
from paroles.application.sample_batches import SampleBatches
from paroles.application.seed import seed_bot_users
from paroles.application.verify_contributions import VerifyContributions
from paroles.domain.contributor_tier import TierRule
from paroles.domain.entry_format import FORMAT_V1, EntryV1
from paroles.domain.enums import (
    ArchiveProvider,
    ArchiveStatus,
    PublisherKind,
    ReplyCapacity,
    StanceLabel,
    TrustTier,
)
from paroles.domain.ids import PersonId, ReplyId, StatementId
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.registry import RegistryPublisher
from paroles.domain.segmentation import segment_statement
from paroles.domain.topics import Taxonomy
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.person_directory import DirectoryPerson
from paroles.ports.repositories import ChangeContext
from paroles.settings import Settings

TESTS = Path(__file__).resolve().parent
LABELS_OF_A = (
    StanceLabel.SUPPORTS,
    StanceLabel.SUPPORTS,
    StanceLabel.CONTRADICTS,
    StanceLabel.NUANCED,
    StanceLabel.OFF_TOPIC,
)
# The correction of the first statement: one word, far from the passages about pensions.
CORRECTION = ("dans les quinze prochaines années", "dans les vingt prochaines années")
CORRECTION_REASON = "nombre corrigé d'après le compte rendu (jeu de test)"
ARCHIVED_AT = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
# The dates of the statements: the first of the sitting on this day, each next one five days
# earlier (about three years in all), and one in twenty without a date.
LATEST = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
DAYS_APART = 5
UNDATED_EVERY = 20
# The similarity above which a passage gets a theme. Low on purpose: the hashing embedder only
# matches words, and at this value each speaker has several passages for most themes.
TOPIC_THRESHOLD = 0.1
# The reply published on the first statement of the sitting: invented, as its speaker is.
MODERATOR = "moderation-e2e"
MODERATOR_EMAIL = "moderation-e2e@example.org"
REPLY_TEXT = "Ce propos portait sur le calendrier de la réforme, pas sur son principe."
# Every test sends its forms and its searches from the same address.
RATE_LIMIT = 1000
# The lines of a batch the worker reads at their source (S37), as the server's default: a batch
# of the tests is smaller, so every line of it is read.
SAMPLE_SIZE = 20
# The accounts on X of "Personne A": invented handles, no real account.
X_ACCOUNTS = ("compte_a_fictif",)
X_ACCOUNTS_WIKIDATA = ("ancien_compte_a",)


# S24: a fictional newspaper, registered as a medium, and the invented words of its two pages.
NEWSPAPER = RegistryPublisher(
    domain="journal-fictif.fr",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
)
PAGES = "https://www.journal-fictif.fr/e2e/"
QUOTED = "Nous rouvrirons la ligne de train du village avant la fin de l'année prochaine."
UNQUOTED = "Les petites pensions suivront les prix chaque année, sans aucune exception."
FILLER = "".join(
    f"<p>Le conseil a examiné le budget des transports pendant toute la matinée, chapitre"
    f" après chapitre, sans incident notable (paragraphe {n}).</p>"
    for n in range(1, 9)
)


def spoken_at(position: int) -> datetime | None:
    """When the statement at this position of the sitting was said; None for a few."""
    if position % UNDATED_EVERY == UNDATED_EVERY - 1:
        return None
    return LATEST - timedelta(days=DAYS_APART * position)


def _load(name: str, path: Path) -> ModuleType:
    """A test helper module by its path: ``tests`` is not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fakes = _load("paroles_test_fakes", TESTS / "conftest.py")
database = _load("paroles_test_database", TESTS / "integration" / "conftest.py")


def first_sentence(passage: str) -> str:
    """The evidence of a scripted label: whole words of the passage."""
    return passage.split(". ", maxsplit=1)[0].rstrip(".")


async def correct_and_archive(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Correct the first statement of the sitting, cut it again, and archive its source."""
    async with session_factory() as session:
        first = await session.scalar(text("SELECT id FROM statement ORDER BY start_ms LIMIT 1"))
    async with SqlUnitOfWork(session_factory) as uow:
        statement = await uow.statements.get(StatementId(first))
        bot = await uow.users.get_by_handle("bot:exemple")
        assert statement is not None
        assert bot is not None
        old, new = CORRECTION
        assert old in statement.text
        corrected = await uow.statements.update(
            replace(statement, text=statement.text.replace(old, new)),
            ChangeContext(author_id=bot.id, reason=CORRECTION_REASON),
        )
        await uow.passages.replace_for_statement(corrected.id, segment_statement(corrected))
        await uow.commit()
    async with session_factory() as session, session.begin():
        source = await session.scalar(text("SELECT id FROM source LIMIT 1"))
        url = await session.scalar(text("SELECT canonical_url FROM source LIMIT 1"))
        session.add(
            SourceArchiveRow(
                source_id=source,
                provider=ArchiveProvider.WAYBACK,
                archive_url=f"https://web.archive.org/web/{ARCHIVED_AT:%Y%m%d%H%M%S}/{url}",
                captured_at=ARCHIVED_AT,
                status=ArchiveStatus.OK,
            )
        )


async def add_x_accounts(
    session_factory: async_sessionmaker[AsyncSession], person_id: PersonId
) -> None:
    """Give the person their accounts on X, checked and from Wikidata, as ``registry sync``
    does: through the repository, with a revision."""
    async with SqlUnitOfWork(session_factory) as uow:
        person = await uow.persons.get(person_id)
        bot = await uow.users.get_by_handle("bot:exemple")
        assert person is not None
        assert bot is not None
        await uow.persons.update(
            replace(person, x_accounts=X_ACCOUNTS, x_accounts_wikidata=X_ACCOUNTS_WIKIDATA),
            ChangeContext(author_id=bot.id, reason="registry sync (jeu de test)"),
        )
        await uow.commit()


async def publish_reply(
    session_factory: async_sessionmaker[AsyncSession], settings: Settings, mailer: Any
) -> None:
    """Publish one reply to the first statement of the sitting, as the moderation does: the
    request, the check of who asks, then the publication, by a moderator account."""

    def uow_factory() -> SqlUnitOfWork:
        return SqlUnitOfWork(session_factory)

    assert settings.pii_key is not None
    assert settings.auth_secret is not None
    async with session_factory() as session:
        first = await session.scalar(text("SELECT id FROM statement ORDER BY start_ms LIMIT 1"))
    cipher = FernetCipher(settings.pii_key.get_secret_value())
    secret = settings.auth_secret.get_secret_value()
    await add_moderator(
        uow_factory(),
        MODERATOR,
        now=lambda: datetime.now(UTC),
        secret=secret,
        address=seal_address(MODERATOR_EMAIL, cipher=cipher, key=secret),
    )
    request = RequestReply(
        uow_factory,
        cipher,
        mailer,
        site_url=settings.public_site_url,
        rate_limit=1,
        rate_window_s=settings.report_rate_window_s,
        max_chars=settings.reply_max_chars,
    )
    receipt = await request.run(
        statement_id=StatementId(first),
        requester_name="Personne A",
        requester_capacity=ReplyCapacity.PERSON,
        requester_email="personne.a@example.org",
        text=REPLY_TEXT,
        fingerprint="e2e-setup",
    )
    replies = HandleReply(uow_factory)
    reply_id = ReplyId(UUID(receipt.reference))
    await replies.verify(
        reply_id, means="jeu de test : aucune personne réelle", moderator_handle=MODERATOR
    )
    await replies.publish(reply_id, moderator_handle=MODERATOR)


async def prepare(app_url: str, settings: Settings, mailer: Any) -> ClaimModels:
    """Load the sitting, fill the vector index, script a label for each passage, and publish
    a reply."""
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        persons = await database.load_sitting(SqlUnitOfWork(session_factory), spoken_at)
        # The import bots, as `make seed` makes them: a published contribution's publisher is
        # written in the registry bot's name (S24).
        await seed_bot_users(SqlUnitOfWork(session_factory), lambda: datetime.now(UTC))
        await correct_and_archive(session_factory)
        await add_x_accounts(session_factory, persons["A"].id)
        await publish_reply(session_factory, settings, mailer)
        embedder = fakes.HashingEmbedder()
        await EmbedPassages(lambda: SqlUnitOfWork(session_factory), embedder).run()
        taxonomy = Taxonomy(load_topics(TESTS / "fixtures" / "topics" / "topics.yaml"))
        assigner = CentroidTopicAssigner(embedder, taxonomy, threshold=TOPIC_THRESHOLD)
        await AssignTopics(lambda: SqlUnitOfWork(session_factory), LabelTopics(assigner)).run()
        async with session_factory() as session:
            rows = await session.execute(
                text(
                    # The order of the sitting, which cutting a statement again does not change.
                    "SELECT p.person_id, p.text FROM passage p"
                    " JOIN statement s ON s.id = p.statement_id ORDER BY s.start_ms, p.ordinal"
                )
            )
            script: dict[str, Any] = {}
            turn = 0
            for row in rows:
                label = StanceLabel.SUPPORTS
                if row.person_id == persons["A"].id:
                    label = LABELS_OF_A[turn % len(LABELS_OF_A)]
                    turn += 1
                evidence = None if label is StanceLabel.OFF_TOPIC else first_sentence(row.text)
                script[row.text] = (label, evidence, 0.9)
    finally:
        await engine.dispose()
    # No summary writer: the MVP writes none (ADR-0030).
    return ClaimModels(embedder=embedder, classifier=fakes.ScriptedStanceClassifier(script))


def page_of(said: str) -> str:
    """An article long enough to be read in full, with ``said`` in its first paragraph."""
    return f"""<!doctype html><html lang="fr"><head><title>Entretien fictif</title></head><body>
<main><article><h1>Entretien fictif</h1>
<p>La députée a répondu sans détour. {said} Puis elle a quitté la salle.</p>
{FILLER}
</article></main></body></html>"""


class NewspaperPages:
    """The fetcher of the worker: the two pages of the fictional newspaper, at any address under
    their path; every other address is not found. Nothing leaves the machine."""

    async def fetch(self, url: str) -> FetchedPage | FetchFailure:
        if url.startswith(f"{PAGES}cite/"):
            html = page_of(f"« {QUOTED} »")
        elif url.startswith(f"{PAGES}resume/"):
            html = page_of(UNQUOTED)
        else:
            return FetchFailure(FetchOutcome.NOT_FOUND, "http_404")
        return FetchedPage(
            final_url=url,
            status=200,
            content_type="text/html",
            text=html,
            body=html.encode(),
            fetched_at=datetime.now(UTC),
            content_type_header="text/html; charset=UTF-8",
        )


class NoTweets:
    """No tweet is read in these tests."""

    async def read(self, tweet_url: str) -> FetchFailure:
        return FetchFailure(FetchOutcome.NOT_FOUND, "http_404")


class AnyHumanDirectory:
    """Wikidata for the tests (S25): every item is a fictional human named after its QID
    (``person_name``), so a test that draws a QID knows the name a moderator accepts."""

    async def fetch(self, qids: Sequence[str]) -> Mapping[str, DirectoryPerson]:
        return {
            qid: DirectoryPerson(
                qid=qid,
                labels={"fr": person_name(qid)},
                country_codes=("FR",),
                is_human=True,
            )
            for qid in qids
        }


def person_name(qid: str) -> str:
    """The name of the fictional human of an item (frontend/tests/e2e/moderation-person.spec.ts)."""
    return f"Élue fictive {qid}"


def add_work(app: FastAPI, app_url: str, snapshots: Path) -> None:
    """``POST /__e2e/work``: the worker of the checks of the contributions, then of the samples
    of the batches (S37), once, as ``make worker --once`` would.

    For this test API only: the end-to-end tests decide when the checks run.
    """
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    worker = VerifyContributions(
        lambda: SqlUnitOfWork(session_factory),
        fetcher=NewspaperPages(),
        tweets=NoTweets(),
        reader=InProcessReader(),
        snapshots=FileSnapshotStore(snapshots),
        publishers=RegisteredPublishers((NEWSPAPER,)),
        writer=EntryWriter(publishers={NEWSPAPER.domain: NEWSPAPER}),
        policy=RetryPolicy(),
        tier_rule=TierRule(),
        work_timeout_s=30.0,
        engine_version="e2e",
        clock=lambda: datetime.now(UTC),
    )

    sampler = SampleBatches(
        lambda: SqlUnitOfWork(session_factory),
        fetcher=NewspaperPages(),
        reader=InProcessReader(),
        publishers=RegisteredPublishers((NEWSPAPER,)),
        policy=RetryPolicy(),
        sample_size=SAMPLE_SIZE,
        work_timeout_s=30.0,
        engine_version="e2e",
        clock=lambda: datetime.now(UTC),
    )

    async def work() -> dict[str, int]:
        checked = await worker.run_once()
        return {"checked": len(checked), "sampled": len(await sampler.run_once())}

    app.add_api_route("/__e2e/work", work, methods=["POST"], include_in_schema=False)


def add_importers(app: FastAPI, app_url: str) -> None:
    """``POST /__e2e/importer?handle=…``: the importer's role for this account (S37), as the
    maintainer gives it from the command line.

    For this test API only: a test makes an importer of an account it signed up.
    """
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def importer(handle: str) -> dict[str, str]:
        change = await grant_importer(SqlUnitOfWork(session_factory), handle)
        return {"change": change.value}

    app.add_api_route("/__e2e/importer", importer, methods=["POST"], include_in_schema=False)


def add_imports(app: FastAPI, app_url: str) -> None:
    """``POST /__e2e/import?words=…``: an import of one speech of "Personne B", in a source of
    its own, whose publisher the registry does not know: held for a moderator (S35b).

    For this test API only: the maintainer imports from the command line.
    """
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    service = ImportStatements(
        lambda: SqlUnitOfWork(session_factory),
        publishers={},
        now=lambda: datetime.now(UTC),
        engine_version="e2e",
    )

    async def import_one(words: str) -> dict[str, int]:
        async with SqlUnitOfWork(session_factory) as uow:
            [person] = await uow.persons.search("Personne B", 1)
        record = secrets.token_hex(8)
        entry = EntryV1.model_validate(
            {
                "format": FORMAT_V1,
                "person": {"wikidata_qid": person.wikidata_qid},
                "text": words,
                "language": "fr",
                "spoken_at": "2026-11-26",
                "source": {
                    "url": f"https://conseil-fictif.example/seances/{record}",
                    "kind": "parliament_record",
                    "external_id": record,
                    "title": "Séance fictive du conseil",
                    "publisher_domain": "conseil-fictif.example",
                    "license": "etalab-2.0",
                },
                "attribution": {"method": "metadata", "evidence": "fictif"},
                "provenance": {
                    "adapter": "exemple",
                    "adapter_version": "1",
                    "source_record_id": record,
                    "retrieved_at": "2026-12-02T10:00:00+00:00",
                },
            }
        )
        return asdict(await service.run([(1, entry)], contributor_handle="bot:exemple"))

    app.add_api_route("/__e2e/import", import_one, methods=["POST"], include_in_schema=False)


def add_outbox(app: FastAPI, mailer: Any) -> None:
    """``GET /__e2e/outbox?to=…``: the link of the last mail the server sent to this address.

    For this test API only: the end-to-end tests read their sign-in links here.
    """

    async def outbox(to: str) -> dict[str, str | None]:
        for mail in reversed(mailer.sent):
            if mail.to == to:
                return {"subject": mail.subject, "link": mail.console_link}
        raise HTTPException(404, detail="No mail was sent to this address.")

    app.add_api_route("/__e2e/outbox", outbox, methods=["GET"], include_in_schema=False)


def write_publishers(registry: Path) -> None:
    """The registry of publishers of this run: the fictional newspaper, as the worker knows it."""
    (registry / PUBLISHERS_FILE).write_text(
        "publishers:\n"
        f"  - domain: {NEWSPAPER.domain}\n"
        f"    name: {NEWSPAPER.name}\n"
        f"    kind: {NEWSPAPER.kind.value}\n"
        f"    trust_tier: {NEWSPAPER.trust_tier.value}\n"
        "    allowlisted_for_av: false\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument(
        "--origin", default="http://127.0.0.1:3010", help="the web app, allowed by CORS"
    )
    arguments = parser.parse_args()

    with (
        database.postgres_container(driver="psycopg") as container,
        tempfile.TemporaryDirectory(prefix="paroles-e2e-") as snapshots,
        tempfile.TemporaryDirectory(prefix="paroles-e2e-registry-") as registry,
    ):
        write_publishers(Path(registry))
        database.create_app_role(container)
        owner_url = container.get_connection_url()
        command.upgrade(database.alembic_config(owner_url), "head")
        app_url = database.as_app_role(owner_url)
        settings = Settings(
            _env_file=None,
            env="test",
            database_url=owner_url,
            app_database_url=app_url,
            api_cors_origins=[arguments.origin],
            fingerprint_salt="e2e-not-a-secret",
            claim_rate_limit=RATE_LIMIT,
            report_rate_limit=RATE_LIMIT,
            # Made for this run and never written anywhere: nothing it encrypts outlives it.
            pii_key=SecretStr(Fernet.generate_key().decode()),
            auth_secret=SecretStr(secrets.token_urlsafe(32)),
            link_client_limit=RATE_LIMIT,
            link_address_hourly_limit=RATE_LIMIT,
            link_address_daily_limit=RATE_LIMIT,
            public_site_url=arguments.origin,
            # The moderation reads what the worker kept, and the publishers of this run.
            registry_dir=Path(registry),
            snapshot_dir=Path(snapshots),
        )
        mailer = fakes.RecordingMailer()
        models = asyncio.run(prepare(app_url, settings, mailer))
        app = create_app(settings, claims=models, mailer=mailer, directory=AnyHumanDirectory())
        add_outbox(app, mailer)
        add_work(app, app_url, Path(snapshots))
        add_importers(app, app_url)
        add_imports(app, app_url)
        uvicorn.run(app, host="127.0.0.1", port=arguments.port, access_log=False)


if __name__ == "__main__":
    main()
