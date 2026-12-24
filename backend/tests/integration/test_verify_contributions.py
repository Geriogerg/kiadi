# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of the contributions S20 leaves waiting (roadmap S21, ADR-0034 points 1, 3, 4, 5,
8, 9 and 17): the worker reads the source, finds the words or not, keeps a copy of the page,
and publishes, refuses or holds the contribution for review.

No network: a fake fetcher answers per address and counts its calls, a fake reader of tweets
answers per tweet as oEmbed would; pages are read in this process (one test reads through the
production reader, in a child process). A fake clock. Fictional persons, accounts, sites, pages
and tweets; invented words and handles only.
"""

import asyncio
import gzip
import hashlib
import itertools
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.conftest import RecordingMailer
from typer.testing import CliRunner

from paroles.adapters.db.retention import purge_snapshot_rows
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.web.extraction import ChildProcessReader, InProcessReader
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.embed_passages import EmbedPassages
from paroles.application.entry_writer import EntryWriter
from paroles.application.search_passages import SearchPassages
from paroles.application.seed import seed_bot_users
from paroles.application.verify_contributions import Checked, VerifyContributions
from paroles.cli.main import app as cli
from paroles.domain.accounts import TERMS_VERSION
from paroles.domain.contribution_entry import StatementProposal
from paroles.domain.contributor_tier import TierRule
from paroles.domain.entities import AppUser, Contribution, Person, Source, Statement
from paroles.domain.enums import (
    ContributionKind,
    ContributionStatus,
    DataLayer,
    OriginKind,
    PersonKind,
    PersonStatus,
    PublisherKind,
    SourceKind,
    TrustTier,
    UserKind,
    VerificationLevel,
    Visibility,
)
from paroles.domain.ids import ContributionId, PersonId, SourceId, StatementId, UserId, uuid7
from paroles.domain.person_proposal import PersonProposal
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.recordings import MediaSpan
from paroles.domain.registry import RegistryPublisher
from paroles.domain.search import SearchFilters
from paroles.domain.segmentation import segment_statement
from paroles.domain.verification_queue import RetryPolicy
from paroles.domain.x_addresses import tweet_status_id
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import ChangeContext
from paroles.ports.tweets import Tweet, TweetUnavailable

from .conftest import (
    AUTH_SECRET,
    LOCK_WAIT_S,
    account_api,
    sent_before_s21,
    signed_up,
    waiting_for_the_account,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
QID = "Q999999901"
NAME = "Camille Fictive"
ENGINE_VERSION = "9.9.9"
# What the contributor typed, and the same words as the page writes them (its apostrophe).
TYPED = "Nous ouvrirons douze classes l'an prochain dans le canton."
ON_THE_PAGE = (
    "Nous ouvrirons douze classes l\N{RIGHT SINGLE QUOTATION MARK}an prochain dans le canton."
)
# Other words of the same person, for a second contribution.
SECOND_SAID = "Les familles auront une réponse avant les vacances de printemps."
KNOWN = "https://www.journal-fictif.fr/politique/lycees-douze-classes"
UNKNOWN = "https://blog-inconnu.fr/billets/lycees"
TITLE = "Lycées : douze classes de plus"
MEDIA = RegistryPublisher(
    domain="journal-fictif.fr",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
)
# X, as the registry lists it (data/registry/publishers.yaml): a platform where anyone posts.
X_PLATFORM = RegistryPublisher(
    domain="x.com",
    name="X",
    kind=PublisherKind.SOCIAL_PLATFORM,
    trust_tier=TrustTier.UNVERIFIED,
)
FILLER = "".join(
    f"<p>Le conseil régional a examiné le budget des lycées pendant toute la matinée, "
    f"chapitre après chapitre, sans incident notable (paragraphe {n}).</p>"
    for n in range(1, 9)
)


def article(said: str = ON_THE_PAGE, *, title: str = TITLE, also: str = "") -> str:
    """A page of a fictional newspaper: an article long enough to be read in full, ``said``
    between quotation marks (``also`` too, later, if given), a comments section."""
    later = f"<p>Plus tard, elle a ajouté : « {also} »</p>" if also else ""
    return f"""<!doctype html><html lang="fr"><head><title>{title}</title></head><body>
<header><nav><a href="/">Accueil</a> <a href="/politique">Politique</a></nav></header>
<main><article><h1>{title}</h1>
<p>La présidente a tranché devant les élus. « {said} » Elle a quitté la salle.</p>
{later}
{FILLER}
</article></main>
<section id="comments"><h2>Commentaires</h2>
<div class="comment"><p>Enfin une bonne nouvelle pour les familles.</p></div></section>
</body></html>"""


Answer = FetchedPage | FetchFailure | Callable[[], Awaitable[FetchedPage | FetchFailure]]


class FakeFetcher:
    """Answers each address as it was set up; remembers every address it was asked for."""

    def __init__(self, answers: dict[str, Answer] | None = None) -> None:
        self.answers = dict(answers or {})
        self.calls: list[str] = []

    async def fetch(self, url: str) -> FetchedPage | FetchFailure:
        self.calls.append(url)
        answer = self.answers[url]
        return await answer() if callable(answer) else answer


TweetAnswer = Tweet | TweetUnavailable | FetchFailure


class FakeTweets:
    """Stands for the oEmbed reader: answers each tweet (by its id) as it was set up; remembers
    every address it was asked for."""

    def __init__(self, answers: dict[str, TweetAnswer] | None = None) -> None:
        self.answers = dict(answers or {})
        self.calls: list[str] = []

    async def read(self, tweet_url: str) -> TweetAnswer:
        self.calls.append(tweet_url)
        status_id = tweet_status_id(tweet_url)
        assert status_id is not None, "only the address of a tweet is read"
        return self.answers[status_id]


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


DECLARED = "text/html; charset=UTF-8"  # the Content-Type of every page, as received


def received(url: str, html: str, *, at: datetime = NOW) -> FetchedPage:
    return FetchedPage(
        final_url=url,
        status=200,
        content_type="text/html",
        text=html,
        body=html.encode(),
        fetched_at=at,
        content_type_header=DECLARED,
    )


class Site:
    """A database with its bots, one fictional person, one contributor's account, a folder of
    copies, a clock, and the worker the tests run."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], folder: Path) -> None:
        self.session_factory = session_factory
        self.folder = folder
        self.clock = Clock()
        self.logged: list[tuple[str, dict[str, Any]]] = []
        self.person = Person(
            id=PersonId(uuid7()),
            display_name=NAME,
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.CURATED,
            wikidata_qid=QID,
        )
        self.account = AppUser(
            id=UserId(uuid7()), kind=UserKind.HUMAN, handle="camille-temoin", created_at=NOW
        )

    def uow(self) -> SqlUnitOfWork:
        return SqlUnitOfWork(self.session_factory)

    async def open(self) -> "Site":
        await seed_bot_users(self.uow(), lambda: NOW)
        async with self.uow() as uow:
            registry = await uow.users.get_by_handle("bot:registry")
            assert registry is not None
            await uow.persons.add(self.person, ChangeContext(author_id=registry.id, reason="test"))
            await uow.users.add(self.account)
            await uow.terms.accept(self.account.id, TERMS_VERSION, at=NOW)
            await uow.commit()
        return self

    async def submit(
        self,
        url: str = KNOWN,
        said: str = TYPED,
        *,
        kind: SourceKind = SourceKind.PRESS_ARTICLE,
        account: AppUser | None = None,
        person: Person | None = None,
        timestamp: MediaSpan | None = None,
    ) -> ContributionId:
        """A contribution as the site's form sends it, waiting for its checks."""
        contributions = Contributions(self.uow, max_quote_chars=3000, clock=self.clock)
        view = await contributions.submit(
            account or self.account,
            person_id=(person or self.person).id,
            proposal=StatementProposal(
                text=said, language="fr", source_url=url, source_kind=kind, timestamp=timestamp
            ),
        )
        return view.contribution.id

    async def sent_before_s21(self, url: str, said: str = TYPED) -> ContributionId:
        """A contribution S20 took and S21 refuses when it is sent, waiting for its checks."""
        return await sent_before_s21(
            self.session_factory, self.account, self.person, url, said=said, at=self.clock()
        )

    def log(self, event: str, /, **fields: Any) -> None:
        self.logged.append((event, fields))

    async def add_account(self, handle: str) -> AppUser:
        account = AppUser(
            id=UserId(uuid7()), kind=UserKind.HUMAN, handle=handle, created_at=self.clock()
        )
        async with self.uow() as uow:
            await uow.users.add(account)
            await uow.terms.accept(account.id, TERMS_VERSION, at=self.clock())
            await uow.commit()
        return account

    async def add_person(self, name: str, qid: str) -> Person:
        person = Person(
            id=PersonId(uuid7()),
            display_name=name,
            kind=PersonKind.POLITICIAN,
            layer=DataLayer.CURATED,
            wikidata_qid=qid,
        )
        async with self.uow() as uow:
            registry = await uow.users.get_by_handle("bot:registry")
            assert registry is not None
            await uow.persons.add(person, ChangeContext(author_id=registry.id, reason="test"))
            await uow.commit()
        return person

    async def x_accounts(
        self, *, checked: tuple[str, ...] = (), wikidata: tuple[str, ...] = ()
    ) -> None:
        """Give the site's person these accounts on X, as `paroles registry sync` would."""
        self.person = replace(self.person, x_accounts=checked, x_accounts_wikidata=wikidata)
        async with self.uow() as uow:
            registry = await uow.users.get_by_handle("bot:registry")
            assert registry is not None
            await uow.persons.update(
                self.person, ChangeContext(author_id=registry.id, reason="test")
            )
            await uow.commit()

    def worker(
        self,
        fetcher: FakeFetcher,
        *,
        tweets: FakeTweets | None = None,
        reader: PageReader | None = None,
        uow_factory: Callable[[], SqlUnitOfWork] | None = None,
        **options: Any,
    ) -> VerifyContributions:
        settings: dict[str, Any] = {
            "policy": RetryPolicy(),
            "tier_rule": TierRule(),
            "work_timeout_s": 30.0,
        } | options
        return VerifyContributions(
            uow_factory or self.uow,
            fetcher=fetcher,
            tweets=tweets or FakeTweets(),
            reader=reader or InProcessReader(),
            snapshots=FileSnapshotStore(self.folder),
            publishers=RegisteredPublishers((MEDIA, X_PLATFORM)),
            writer=EntryWriter(
                publishers={publisher.domain: publisher for publisher in (MEDIA, X_PLATFORM)}
            ),
            engine_version=ENGINE_VERSION,
            clock=self.clock,
            log=self.log,
            **settings,
        )

    async def rows(self, query: str, **params: Any) -> list[Any]:
        async with self.session_factory() as session:
            return list(await session.execute(text(query), params))

    async def one(self, query: str, **params: Any) -> Any:
        [row] = await self.rows(query, **params)
        return row

    async def contribution(self, contribution_id: ContributionId) -> Any:
        return await self.one("SELECT * FROM contribution WHERE id = :id", id=contribution_id)

    async def checks(self, contribution_id: ContributionId) -> list[tuple[str, str, str]]:
        found = await self.rows(
            "SELECT kind, result, details FROM verification_check WHERE contribution_id = :id"
            " ORDER BY kind",
            id=contribution_id,
        )
        return [(row.kind, row.result, row.details["code"]) for row in found]

    async def statements(self) -> list[Any]:
        return await self.rows("SELECT * FROM statement ORDER BY id")

    def files(self, part: str) -> list[Path]:
        folder = self.folder / part
        return sorted(folder.iterdir()) if folder.exists() else []


@pytest.fixture
async def site(session_factory: async_sessionmaker[AsyncSession], tmp_path: Path) -> Site:
    return await Site(session_factory, tmp_path / "snapshots").open()


# --- A quote found, a quote absent ----------------------------------------------------------------


# S21-D4 (ADR-0034 points 2, 6, 8, 9): words found between quotation marks on the page of a
# registered newspaper are published auto-verified: the page's own characters, in the
# community layer, in the name of the contributor; the source takes the page's address, title
# and publisher (created by bot:registry); a copy of the page is kept and referenced.
async def test_a_quote_found_on_a_known_site_is_published_auto_verified(site: Site) -> None:
    html = article()
    fetcher = FakeFetcher({KNOWN: received(KNOWN, html)})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "published")]
    assert fetcher.calls == [KNOWN]
    contribution = await site.contribution(contribution_id)
    assert (contribution.status, contribution.decided_at) == ("published", NOW)
    [statement] = await site.statements()
    assert statement.text == ON_THE_PAGE  # the page's apostrophe, never the typed one
    assert (statement.layer, statement.verification_level, statement.visibility) == (
        "community",
        "auto_verified",
        "public",
    )
    assert (statement.contributor_id, statement.contribution_id) == (
        site.account.id,
        contribution_id,
    )
    assert statement.source_record_id == str(contribution_id)
    assert statement.person_id == site.person.id
    source = await site.one("SELECT * FROM source WHERE id = :id", id=statement.source_id)
    assert (source.canonical_url, source.title, source.layer, source.origin) == (
        KNOWN,
        TITLE,
        "community",
        "contribution",
    )
    publisher = await site.one("SELECT * FROM publisher WHERE id = :id", id=source.publisher_id)
    assert (publisher.domain, publisher.trust_tier) == (
        "journal-fictif.fr",
        "identified_media",
    )
    by_registry = await site.one(
        "SELECT u.handle FROM revision r JOIN app_user u ON u.id = r.author_id"
        " WHERE r.entity_type = 'publisher' AND r.entity_id = :id",
        id=publisher.id,
    )
    assert by_registry.handle == "bot:registry"
    passages = await site.rows(
        "SELECT text, is_searchable FROM passage WHERE statement_id = :id", id=statement.id
    )
    assert [(row.text, row.is_searchable) for row in passages] == [(ON_THE_PAGE, True)]
    for entity, entity_id in (("statement", statement.id), ("source", source.id)):
        revision = await site.one(
            "SELECT author_id, reason, contribution_id FROM revision"
            " WHERE entity_type = :type AND entity_id = :id",
            type=entity,
            id=entity_id,
        )
        assert revision.author_id == site.account.id
        assert revision.reason.startswith(
            f"contribution checked by paroles-verifier {ENGINE_VERSION}"
        )
        assert revision.contribution_id == contribution_id

    assert await site.checks(contribution_id) == [
        ("archive_created", "pass", "staged"),
        ("duplicate", "pass", "no_duplicate"),
        ("public_figure", "pass", "active_person"),
        ("publisher_allowlist", "pass", "registered"),
        ("schema_valid", "pass", "valid"),
        ("text_match", "pass", "verbatim"),
        ("url_reachable", "pass", "reachable"),
    ]
    engines = await site.rows(
        "SELECT DISTINCT engine, engine_version, created_at FROM verification_check"
        " WHERE contribution_id = :id",
        id=contribution_id,
    )
    reader = InProcessReader().version
    assert [tuple(row) for row in engines] == [
        ("paroles-verifier", f"{ENGINE_VERSION}+{reader}", NOW)
    ]

    digest = hashlib.sha256(html.encode()).hexdigest()
    archive = await site.one("SELECT * FROM source_archive WHERE source_id = :id", id=source.id)
    assert (archive.provider, archive.status, archive.storage_key, archive.sha256) == (
        "internal_snapshot",
        "ok",
        f"kept/{digest}.gz",
        digest,
    )
    assert archive.captured_at == NOW
    assert archive.archive_url is None
    assert gzip.decompress((site.folder / archive.storage_key).read_bytes()) == html.encode()
    assert site.files("staging") == []

    step = await site.one(
        "SELECT * FROM pipeline_step WHERE entity_type = 'contribution' AND entity_id = :id",
        id=contribution_id,
    )
    assert (step.step, step.status, step.attempts, step.last_error) == ("verify", "done", 1, None)
    audit = await site.rows(
        "SELECT action, actor_id, details FROM audit_event WHERE target_id = :id"
        " ORDER BY created_at, id",
        id=contribution_id,
    )
    assert [(row.action, row.actor_id, row.details) for row in audit] == [
        ("contribution.auto_checking", None, {"from": "submitted", "to": "auto_checking"}),
        ("contribution.published", None, {"from": "auto_checking", "to": "published"}),
    ]


# S21-D5 (ADR-0009, ADR-0034 point 6): the same words found on a site the registry does not
# know are published as found on an unrated source; no publisher is linked.
async def test_a_quote_found_on_an_unknown_site_is_published_as_found_unrated(site: Site) -> None:
    fetcher = FakeFetcher({UNKNOWN: received(UNKNOWN, article())})
    contribution_id = await site.submit(UNKNOWN)

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "published")]
    [statement] = await site.statements()
    assert (statement.text, statement.verification_level, statement.visibility) == (
        ON_THE_PAGE,
        "quote_found_unrated_source",
        "public",
    )
    source = await site.one("SELECT * FROM source WHERE id = :id", id=statement.source_id)
    assert (source.canonical_url, source.publisher_id) == (UNKNOWN, None)
    assert ("publisher_allowlist", "fail", "unknown_publisher") in await site.checks(
        contribution_id
    )
    assert await site.rows("SELECT * FROM publisher") == []
    assert len(site.files("kept")) == 1


async def evidence(site: Site, contribution_id: ContributionId) -> Any:
    return await site.one(
        "SELECT * FROM contribution_evidence WHERE contribution_id = :id", id=contribution_id
    )


# S21-D6 (principle 4, ADR-0034 points 2 and 8): words absent from a page read in full contradict
# the contribution: never public, nothing written but its checks, its status and the evidence a
# moderator reads (the copy of the page, kept).
async def test_a_quote_absent_from_a_readable_page_is_never_public(site: Site) -> None:
    html = article("Nous fermerons trois classes dans le canton.")
    fetcher = FakeFetcher({KNOWN: received(KNOWN, html)})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    assert (await site.contribution(contribution_id)).status == "awaiting_review"
    assert await site.statements() == []
    assert await site.rows("SELECT * FROM source") == []
    assert ("text_match", "fail", "not_found") in await site.checks(contribution_id)
    digest = hashlib.sha256(html.encode()).hexdigest()
    kept = await evidence(site, contribution_id)
    assert (kept.storage_key, kept.sha256, kept.final_url, kept.captured_at) == (
        f"kept/{digest}.gz",
        digest,
        KNOWN,
        NOW,
    )
    # The Content-Type as received names the charset: S25 decodes the copy as the worker did.
    assert kept.content_type == DECLARED
    assert gzip.decompress((site.folder / kept.storage_key).read_bytes()) == html.encode()
    assert site.files("staging") == []


# S21-D7 (ADR-0034 point 3): a page that is gone (404, 410) proves nothing either way: the
# contribution waits for a moderator, never public; nothing was received, nothing is kept.
async def test_a_dead_link_is_never_public(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: FetchFailure(FetchOutcome.NOT_FOUND, "http_410")})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    assert await site.statements() == []
    checks = await site.checks(contribution_id)
    assert ("url_reachable", "fail", "http_410") in checks
    assert ("text_match", "needs_review", "page_not_found") in checks
    assert await site.rows("SELECT * FROM contribution_evidence") == []
    assert site.files("kept") == site.files("staging") == []


# A page that shows nothing without JavaScript: no text to look for the words in.
EMPTY_PAGE = (
    '<!doctype html><html lang="fr"><head><title>Application</title></head>'
    '<body><div id="app"></div><script src="/app.js"></script></body></html>'
)


async def make_regular(site: Site) -> None:
    """Make the site's account regular (ADR-0034 point 5): ten contributions that published a
    new statement, each on its own page, then thirty-one days without a setback."""
    pages = {f"{KNOWN}-{n}": received(f"{KNOWN}-{n}", article()) for n in range(10)}
    for url in pages:
        await site.submit(url)
    published = await site.worker(FakeFetcher(pages)).run_once()
    assert {checked.outcome for checked in published} == {"published"}
    site.clock.advance(days=31)


# S21-D8 (ADR-0009, ADR-0034 point 5): words that could not be looked for (a page without text)
# wait for a moderator when a new account sends them; a regular account's are published with
# the label unverifiable, outside the default search.
async def test_a_page_without_text_waits_for_review_from_a_new_account_and_is_public_unverifiable_from_a_regular_one(  # noqa: E501
    site: Site,
) -> None:
    await make_regular(site)
    newcomer = await site.add_account("dominique-temoin")
    fetcher = FakeFetcher({UNKNOWN: received(UNKNOWN, EMPTY_PAGE, at=site.clock())})
    from_regular = await site.submit(UNKNOWN)
    from_new = await site.submit(UNKNOWN, SECOND_SAID, account=newcomer)  # not the same words

    done = await site.worker(fetcher).run_once()

    assert done == [
        Checked(from_regular, "published"),
        Checked(from_new, "awaiting_review"),
    ]
    for contribution_id in (from_regular, from_new):
        [(kind, result, _)] = [
            check for check in await site.checks(contribution_id) if check[0] == "text_match"
        ]
        assert (kind, result) == ("text_match", "error")
    [statement] = await site.rows(
        "SELECT * FROM statement WHERE contribution_id = :id", id=from_regular
    )
    assert (statement.verification_level, statement.visibility) == ("unverifiable", "public")
    assert statement.text == TYPED  # nothing was read: the words as they were sent
    passages = await site.rows(
        "SELECT is_searchable FROM passage WHERE statement_id = :id", id=statement.id
    )
    assert passages
    assert not any(row.is_searchable for row in passages)
    assert await site.rows("SELECT * FROM statement WHERE contribution_id = :id", id=from_new) == []
    assert (await evidence(site, from_new)).final_url == UNKNOWN


# S21-D9 (ADR-0034 point 4): an audio or a video is never downloaded; a moderator listens at its
# moment until the transcription comes. Nothing is fetched, nothing is kept.
@pytest.mark.parametrize("kind", [SourceKind.VIDEO, SourceKind.AUDIO])
async def test_an_audio_or_video_contribution_waits_for_review_without_reading_the_page(
    site: Site, kind: SourceKind
) -> None:
    fetcher = FakeFetcher()
    contribution_id = await site.submit(
        "https://videos-fictives.fr/emission/42", kind=kind, timestamp=MediaSpan(61_000, 75_000)
    )

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    assert fetcher.calls == []
    assert ("asr_match", "needs_review", "transcription_not_connected") in await site.checks(
        contribution_id
    )
    assert await site.statements() == []
    assert site.files("kept") == site.files("staging") == []


# --- The queue: pauses, attempts, a lease -------------------------------------------------------

OTHER = "https://www.journal-fictif.fr/politique/un-autre-article"
UNAVAILABLE = FetchFailure(FetchOutcome.TRANSIENT, "http_503")


async def step_of(site: Site, contribution_id: ContributionId) -> Any:
    return await site.one(
        "SELECT * FROM pipeline_step WHERE entity_type = 'contribution' AND entity_id = :id",
        id=contribution_id,
    )


# S21-D10 (ADR-0034 points 1 and 3): a page that cannot be fetched this time is a failed
# attempt, tried again after a pause (1 min first); meanwhile the contributions sent after it go
# first, the one due the earliest first.
async def test_a_failure_is_retried_later_and_the_next_contribution_goes_first(
    site: Site,
) -> None:
    fetcher = FakeFetcher({KNOWN: UNAVAILABLE, OTHER: received(OTHER, article())})
    worker = site.worker(fetcher)
    first = await site.submit()

    tried = await worker.run_once()
    paused = await worker.run_once()
    step = await step_of(site, first)
    waiting = (await site.contribution(first)).status
    site.clock.advance(seconds=30)
    second = await site.submit(OTHER)
    site.clock.advance(seconds=90)
    fetcher.answers[KNOWN] = received(KNOWN, article())
    later = await worker.run_once()

    assert tried == [Checked(first, "retry")]
    assert paused == []
    assert (step.status, step.attempts, step.last_error) == ("failed", 1, "http_503")
    assert waiting == "submitted"
    # The second was due 30 s after the first was made, the first 1 min after its failure.
    assert later == [Checked(second, "published"), Checked(first, "published")]
    assert fetcher.calls == [KNOWN, OTHER, KNOWN]
    assert (await step_of(site, first)).attempts == 2
    assert (await step_of(site, first)).last_error is None
    assert (
        "contribution_check_failed",
        {"contribution": str(first), "attempt": 1, "code": "http_503"},
    ) in site.logged


# S21-D10 (ADR-0034 point 1): five attempts that fail, and the contribution waits for a
# moderator: four tries of its page, 1 min, 10 min, 1 h and 6 h apart, then a fifth attempt
# that reads nothing (could not be checked). Never published by a failure.
async def test_five_failures_send_it_to_review(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: UNAVAILABLE})
    worker = site.worker(fetcher)
    contribution_id = await site.submit()

    outcomes = [await worker.run_once()]
    for pause in (
        timedelta(minutes=1),
        timedelta(minutes=10),
        timedelta(hours=1),
        timedelta(hours=6),
    ):
        site.clock.advance(seconds=pause.total_seconds() - 1)
        assert await worker.run_once() == []  # a second too early
        site.clock.advance(seconds=1)
        outcomes.append(await worker.run_once())

    assert [checked.outcome for [checked] in outcomes] == ["retry"] * 4 + ["awaiting_review"]
    assert fetcher.calls == [KNOWN] * 4
    assert await site.checks(contribution_id) == [
        ("text_match", "needs_review", "could_not_be_checked")
    ]
    step = await step_of(site, contribution_id)
    assert (step.status, step.attempts) == ("done", 5)
    assert await site.statements() == []
    assert await worker.run_once() == []


class Killed(BaseException):
    """The worker's process stops in the middle of its work (SIGKILL, a crash)."""


async def killed() -> FetchedPage:
    raise Killed


# S21-D10 (ADR-0034 point 1): a worker killed after its claim leaves the step running; once its
# lease is over (15 min) another takes it, and the attempt the killed one made counts.
async def test_a_worker_killed_after_its_claim_counts_one_attempt(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: killed})
    contribution_id = await site.submit()

    with pytest.raises(Killed):
        await site.worker(fetcher).run_once()
    running = await step_of(site, contribution_id)
    fetcher.answers[KNOWN] = received(KNOWN, article())
    site.clock.advance(minutes=15, seconds=-1)
    during_the_lease = await site.worker(fetcher).run_once()
    site.clock.advance(seconds=1)
    after_it = await site.worker(fetcher).run_once()

    assert (running.status, running.attempts) == ("running", 1)
    assert during_the_lease == []
    assert after_it == [Checked(contribution_id, "published")]
    assert (await step_of(site, contribution_id)).attempts == 2


SAID_BY_AN_ERROR = "mots de la page https://interne.example/secret camille-temoin"


async def broken() -> FetchedPage:
    raise RuntimeError(SAID_BY_AN_ERROR)


async def slow() -> FetchedPage:
    await asyncio.sleep(5)
    raise AssertionError("never this late")


# S21 (ADR-0034 points 1 and 17): any exception of the work, or its time limit, is a failed
# attempt that keeps a fixed code; what the exception said reaches neither the step nor the log.
@pytest.mark.parametrize(("answer", "code"), [(broken, "unexpected_error"), (slow, "work_timeout")])
async def test_an_error_or_a_slow_page_is_a_failed_attempt_with_a_fixed_code(
    site: Site, answer: Answer, code: str
) -> None:
    contribution_id = await site.submit()

    done = await site.worker(FakeFetcher({KNOWN: answer}), work_timeout_s=0.2).run_once()

    assert done == [Checked(contribution_id, "retry")]
    step = await step_of(site, contribution_id)
    assert (step.status, step.last_error) == ("failed", code)
    assert site.logged
    assert all("interne" not in str(fields) for _, fields in site.logged)


# --- Refusals ------------------------------------------------------------------------------------


# S21-D13 (ADR-0009, ADR-0034 point 1): the person must still be one of the site's when the
# contribution is decided: one refused meanwhile, and the contribution is refused.
async def test_a_person_no_longer_active_is_refused(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()
    async with site.uow() as uow:
        registry = await uow.users.get_by_handle("bot:registry")
        assert registry is not None
        await uow.persons.update(
            replace(site.person, status=PersonStatus.REJECTED),
            ChangeContext(author_id=registry.id, reason="test"),
        )
        await uow.commit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert ("public_figure", "fail", "person_not_active") in await site.checks(contribution_id)
    assert await site.statements() == []
    assert site.files("kept") == site.files("staging") == []


# S21-D13 (ADR-0030, ADR-0034 point 13): S20 took any address; an address of X that is not a
# tweet's is refused at the decision, and X is never asked for anything.
async def test_an_x_address_from_before_s21_is_refused_without_a_request(site: Site) -> None:
    fetcher = FakeFetcher()
    contribution_id = await site.sent_before_s21("https://x.com/compte_fictif")

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert fetcher.calls == []
    assert ("schema_valid", "fail", "x_address_not_a_tweet") in await site.checks(contribution_id)
    assert await site.statements() == []


# S22 (ADR-0031): a recording sent as a text before the form refused it is refused at the
# decision, and its page is never read: the server never reads a recording.
async def test_a_recording_address_sent_as_a_text_is_refused_without_reading_it(
    site: Site,
) -> None:
    fetcher = FakeFetcher()
    contribution_id = await site.sent_before_s21("https://www.youtube.com/watch?v=VideoFictiv1")

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert fetcher.calls == []
    assert ("schema_valid", "fail", "recording_address_not_a_recording") in await site.checks(
        contribution_id
    )
    assert await site.statements() == []
    assert site.files("kept") == site.files("staging") == []


# S21 (ADR-0030, ADR-0034 points 13 and 14): a link of another site that redirects to X (the
# fetcher stops there) is refused, even from a regular account: a tweet enters by its own
# address only, never published unverifiable under a shortened link.
async def test_a_link_that_leads_to_x_is_refused_even_from_a_regular_account(site: Site) -> None:
    await make_regular(site)
    shortened = "https://lien-court.fr/abc"
    fetcher = FakeFetcher({shortened: FetchFailure(FetchOutcome.REFUSED, "x_address")})
    contribution_id = await site.submit(shortened, SECOND_SAID)

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert ("schema_valid", "fail", "x_address_not_a_tweet") in await site.checks(contribution_id)
    assert (
        await site.rows("SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id)
        == []
    )


# --- Tweets (ADR-0030, ADR-0034 points 13 to 15) ------------------------------------------------

# The person's account on X, as the maintainer checked it, and another account. Invented handles.
ACCOUNT = "compte_fictif"
ANOTHER_ACCOUNT = "autre_compte"
TWEET_ID = "1890000000000000001"  # an invented id: X made it on 2025-02-13 (UTC)
TWEET_DAY = date(2025, 2, 13)
# The tweet's words as X writes them (its apostrophe), and as a contributor types them.
TWEETED = (
    "Nous ouvrirons douze classes l\N{RIGHT SINGLE QUOTATION MARK}été prochain dans le canton."
)
TWEET_TYPED = "Nous ouvrirons douze classes l'été prochain dans le canton."


def tweet(
    words: str = TWEETED,
    *,
    author: str = ACCOUNT,
    status_id: str = TWEET_ID,
    day: date | None = TWEET_DAY,
    is_retweet: bool = False,
) -> Tweet:
    """A fictional tweet as the oEmbed reader gives it: the embed X documents (the words, a
    picture's link, the signature and the day), and the answer as received."""
    written = "an unreadable day" if day is None else f"{day:%B} {day.day}, {day.year}"
    html = (
        '<blockquote class="twitter-tweet" data-dnt="true"><p lang="fr" dir="ltr">'
        f'{words} <a href="https://t.co/AbCdEf1234">pic.twitter.com/AbCdEf1234</a></p>'
        f"&mdash; Compte Fictif (@{author}) "
        f'<a href="https://twitter.com/{author}/status/{status_id}">{written}</a></blockquote>\n'
    )
    answer = {
        "url": f"https://twitter.com/{author}/status/{status_id}",
        "author_name": "Compte Fictif",
        "author_url": f"https://twitter.com/{author}",
        "html": html,
        "type": "rich",
        "provider_name": "Twitter",
        "version": "1.0",
    }
    return Tweet(
        status_id=status_id,
        author=author,
        html=html,
        day=day,
        language="fr",
        is_retweet=is_retweet,
        answer=json.dumps(answer).encode(),
        read_at=NOW,
    )


async def submit_tweet(
    site: Site,
    url: str = f"https://x.com/{ACCOUNT}/status/{TWEET_ID}",
    said: str = TWEET_TYPED,
    *,
    account: AppUser | None = None,
) -> ContributionId:
    return await site.submit(url, said, kind=SourceKind.SOCIAL_POST, account=account)


# S21-E7 (ADR-0034 point 14): a tweet of an account the maintainer checked, whose words are the
# contributor's, is published auto-verified without a page of X ever read: its words as X writes
# them, its day as oEmbed writes it (to the day), its address https://x.com/<author>/status/<id>
# whatever the address sent, its id as the source's, X as its publisher, the answer of oEmbed as
# the copy of the check.
async def test_a_tweet_of_a_checked_account_is_published_with_its_day(site: Site) -> None:
    await site.x_accounts(checked=("Compte_Fictif",))  # compared casefolded
    fetcher, tweets = FakeFetcher(), FakeTweets({TWEET_ID: tweet()})
    sent = f"https://twitter.com/i/web/status/{TWEET_ID}"
    contribution_id = await submit_tweet(site, f"{sent}?s=20")

    done = await site.worker(fetcher, tweets=tweets).run_once()

    assert done == [Checked(contribution_id, "published")]
    assert fetcher.calls == []  # X is never read as a page
    assert tweets.calls == [sent]
    [statement] = await site.statements()
    assert statement.text == TWEETED  # the tweet's apostrophe, never the typed one
    assert (statement.layer, statement.verification_level, statement.visibility) == (
        "community",
        "auto_verified",
        "public",
    )
    assert (statement.spoken_at, statement.spoken_at_precision) == (
        datetime(2025, 2, 13, tzinfo=UTC),
        "day",
    )
    source = await site.one("SELECT * FROM source WHERE id = :id", id=statement.source_id)
    assert (source.kind, source.canonical_url, source.external_id, source.title) == (
        "social_post",
        f"https://x.com/{ACCOUNT}/status/{TWEET_ID}",
        TWEET_ID,
        None,
    )
    publisher = await site.one("SELECT * FROM publisher WHERE id = :id", id=source.publisher_id)
    assert (publisher.domain, publisher.kind, publisher.trust_tier) == (
        "x.com",
        "social_platform",
        "unverified",  # the account makes the tweet identified, never the platform
    )
    assert await site.checks(contribution_id) == [
        ("archive_created", "pass", "staged"),
        ("duplicate", "pass", "no_duplicate"),
        ("public_figure", "pass", "active_person"),
        ("publisher_allowlist", "pass", "registered"),
        ("schema_valid", "pass", "valid"),
        ("speaker_identity", "pass", "checked_account"),
        ("text_match", "pass", "verbatim"),
        ("url_reachable", "pass", "reachable"),
    ]
    answer = tweet().answer
    digest = hashlib.sha256(answer).hexdigest()
    archive = await site.one("SELECT * FROM source_archive WHERE source_id = :id", id=source.id)
    assert (archive.provider, archive.status, archive.storage_key, archive.captured_at) == (
        "internal_snapshot",
        "ok",
        f"kept/{digest}.gz",
        NOW,
    )
    assert gzip.decompress((site.folder / archive.storage_key).read_bytes()) == answer
    assert site.files("staging") == []


HELD_TWEET = f"https://x.com/i/web/status/{TWEET_ID}"  # the address of a tweet nobody's yet


async def held_answer(site: Site, contribution_id: ContributionId, answer: bytes) -> None:
    """The contribution waits for a moderator with the answer of oEmbed as its evidence, kept
    under the address of the tweet without an author; nothing is published."""
    assert (await site.contribution(contribution_id)).status == "awaiting_review"
    assert await site.statements() == []
    digest = hashlib.sha256(answer).hexdigest()
    kept = await evidence(site, contribution_id)
    assert (kept.storage_key, kept.sha256, kept.final_url, kept.captured_at) == (
        f"kept/{digest}.gz",
        digest,
        HELD_TWEET,
        NOW,
    )
    assert kept.content_type == "application/json"
    assert gzip.decompress((site.folder / kept.storage_key).read_bytes()) == answer
    assert site.files("staging") == []


# S21-E8 (ADR-0034 points 14 and 15): an account Wikidata gives (P2002) and the maintainer did
# not check: the tweet waits for a moderator, with the answer of oEmbed as evidence.
async def test_a_tweet_of_an_account_known_only_from_wikidata_waits_for_review(
    site: Site,
) -> None:
    await site.x_accounts(wikidata=(ACCOUNT,))
    contribution_id = await submit_tweet(site)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: tweet()})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    checks = await site.checks(contribution_id)
    assert ("speaker_identity", "needs_review", "wikidata_account") in checks
    assert ("text_match", "pass", "verbatim") in checks
    await held_answer(site, contribution_id, tweet().answer)


# S21-E8 (ADR-0034 point 14): words another account posted, or that the person's account only
# repeated, wait for a moderator: they are not the person's until someone looks.
@pytest.mark.parametrize(
    ("posted", "code"),
    [
        (tweet(author=ANOTHER_ACCOUNT), "other_account"),
        (tweet(is_retweet=True), "retweet"),
    ],
    ids=["another account", "a retweet"],
)
async def test_a_retweet_or_another_account_waits_for_review(
    site: Site, posted: Tweet, code: str
) -> None:
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: posted})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    assert ("speaker_identity", "needs_review", code) in await site.checks(contribution_id)
    await held_answer(site, contribution_id, posted.answer)


# S21-E8 (principle 4, ADR-0034 points 2 and 14): words absent from a tweet of the person
# contradict the contribution: never public. A tweet whose words cannot be read (a picture
# only) waits for a moderator, even from a regular account: a tweet is never published
# unverifiable with the words as they were typed.
@pytest.mark.parametrize(
    ("posted", "outcome"),
    [
        (tweet("Les familles auront une réponse avant les vacances."), ("fail", "not_found")),
        (tweet(""), ("needs_review", "no_text")),
    ],
    ids=["other words", "no words"],
)
async def test_words_not_in_the_tweet_wait_for_review(
    site: Site, posted: Tweet, outcome: tuple[str, str]
) -> None:
    await make_regular(site)
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: posted})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    checks = await site.checks(contribution_id)
    assert ("text_match", *outcome) in checks
    assert ("speaker_identity", "pass", "checked_account") in checks
    assert (
        await site.rows("SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id)
        == []
    )


class AccountsChangedMeanwhile(FakeTweets):
    """oEmbed answers while the maintainer changes the person's checked accounts and syncs."""

    def __init__(
        self, site: Site, answers: dict[str, TweetAnswer], *, checked: tuple[str, ...]
    ) -> None:
        super().__init__(answers)
        self.site = site
        self.checked = checked

    async def read(self, tweet_url: str) -> TweetAnswer:
        await self.site.x_accounts(checked=self.checked)
        return await super().read(tweet_url)


# S21 (ADR-0034 point 15, review of part e): the decision reads the person's accounts as they
# are committed under its locks: an account taken out of persons.yaml while oEmbed answers stops
# publishing alone; one checked meanwhile publishes.
@pytest.mark.parametrize(
    ("before", "after", "outcome", "speaker"),
    [
        ((ACCOUNT,), (), "awaiting_review", ("needs_review", "other_account")),
        ((), (ACCOUNT,), "published", ("pass", "checked_account")),
    ],
    ids=["revoked", "checked"],
)
async def test_the_decision_reads_the_accounts_of_the_person_as_they_are_now(
    site: Site,
    before: tuple[str, ...],
    after: tuple[str, ...],
    outcome: str,
    speaker: tuple[str, str],
) -> None:
    await site.x_accounts(checked=before)
    contribution_id = await submit_tweet(site)
    tweets = AccountsChangedMeanwhile(site, {TWEET_ID: tweet()}, checked=after)

    done = await site.worker(FakeFetcher(), tweets=tweets).run_once()

    assert done == [Checked(contribution_id, outcome)]
    assert ("speaker_identity", *speaker) in await site.checks(contribution_id)
    if outcome == "awaiting_review":
        await held_answer(site, contribution_id, tweet().answer)


# S21-E8 (principle 1, review of part e): a tweet of the person's checked account that quotes
# another speaker: the words between its quotation marks are not the person's, and wait for a
# moderator even from a regular account; nothing is published.
async def test_words_a_checked_tweet_puts_in_quotation_marks_wait_for_review(site: Site) -> None:
    await make_regular(site)
    await site.x_accounts(checked=(ACCOUNT,))
    quoting = tweet(f"Mon adversaire fictif a déclaré : « {TWEETED} » C’est l’inverse du nôtre.")
    contribution_id = await submit_tweet(site)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: quoting})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    checks = await site.checks(contribution_id)
    assert ("text_match", "needs_review", "quoted_in_tweet") in checks
    assert ("speaker_identity", "pass", "checked_account") in checks
    assert (
        await site.rows("SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id)
        == []
    )


# S21-E8 (ADR-0034 point 14): a tweet X does not show (unknown or deleted, protected, an answer
# without its embed) or that oEmbed refuses to answer for waits for a moderator, whatever the
# account that sends it and the person's accounts: no author was read. Nothing was received,
# nothing is kept.
@pytest.mark.parametrize(
    ("answer", "asked"),
    [
        (TweetUnavailable("not_found"), ("fail", "tweet_not_found")),
        (TweetUnavailable("forbidden"), ("error", "tweet_forbidden")),
        (FetchFailure(FetchOutcome.REFUSED, "too_large"), ("error", "too_large")),
    ],
    ids=["gone", "protected", "refused"],
)
async def test_an_unavailable_tweet_waits_for_review(
    site: Site, answer: TweetAnswer, asked: tuple[str, str]
) -> None:
    await make_regular(site)
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: answer})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    checks = await site.checks(contribution_id)
    assert ("url_reachable", *asked) in checks
    assert ("text_match", "needs_review", "tweet_unavailable") in checks
    assert ("speaker_identity", "needs_review", "author_not_established") in checks
    assert (
        await site.rows("SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id)
        == []
    )
    assert (
        await site.rows(
            "SELECT * FROM contribution_evidence WHERE contribution_id = :id", id=contribution_id
        )
        == []
    )


# ADR-0034 point 8 (review of part e): an answer of oEmbed without the embed of a tweet waits for
# a moderator like any unavailable tweet, and keeps what X answered as its evidence (the shapes
# of a retweet or a quote tweet, not checked online, may give one).
async def test_an_answer_without_an_embed_waits_for_review_with_the_answer_as_evidence(
    site: Site,
) -> None:
    await site.x_accounts(checked=(ACCOUNT,))
    received = b'{"author_url": "https://twitter.com/compte_fictif", "html": "<p>x</p>"}'
    contribution_id = await submit_tweet(site)
    answer = TweetUnavailable("no_embed", answer=received, read_at=NOW)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: answer})).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    checks = await site.checks(contribution_id)
    assert ("url_reachable", "error", "tweet_no_embed") in checks
    assert ("speaker_identity", "needs_review", "author_not_established") in checks
    await held_answer(site, contribution_id, received)


# S21 (ADR-0034 points 1 and 3): oEmbed busy (429, 5xx, a time limit, an error page) is a failed
# attempt, tried again after a pause like a page.
async def test_a_busy_oembed_is_tried_again_later(site: Site) -> None:
    await site.x_accounts(checked=(ACCOUNT,))
    tweets = FakeTweets({TWEET_ID: FetchFailure(FetchOutcome.TRANSIENT, "http_429")})
    contribution_id = await submit_tweet(site)
    worker = site.worker(FakeFetcher(), tweets=tweets)

    tried = await worker.run_once()
    site.clock.advance(minutes=1)
    tweets.answers[TWEET_ID] = tweet()
    later = await worker.run_once()

    assert tried == [Checked(contribution_id, "retry")]
    assert later == [Checked(contribution_id, "published")]


# S21-E8 (ADR-0034 point 14; never a day the source did not state): oEmbed writes the day in a
# time zone it does not say, so it is within a day of the instant the id tells (2025-02-13,
# UTC); further apart, or a day it does not write in its known form, and a moderator looks.
@pytest.mark.parametrize(
    ("day", "outcome", "code"),
    [
        (date(2025, 2, 12), "published", "reachable"),
        (date(2025, 2, 14), "published", "reachable"),
        (date(2025, 2, 15), "awaiting_review", "tweet_day_disagrees"),
        (date(2024, 2, 13), "awaiting_review", "tweet_day_disagrees"),
        (None, "awaiting_review", "tweet_day_unread"),
    ],
)
async def test_a_tweet_whose_day_disagrees_with_its_id_waits_for_review(
    site: Site, day: date | None, outcome: str, code: str
) -> None:
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site)

    done = await site.worker(
        FakeFetcher(), tweets=FakeTweets({TWEET_ID: tweet(day=day)})
    ).run_once()

    assert done == [Checked(contribution_id, outcome)]
    result = "pass" if outcome == "published" else "needs_review"
    assert ("url_reachable", result, code) in await site.checks(contribution_id)
    if outcome == "published":
        [statement] = await site.statements()
        assert statement.spoken_at == datetime(day.year, day.month, day.day, tzinfo=UTC)


# --- The same words already there (ADR-0034 point 7) ----------------------------------------------

RECORD_TITLE = "Compte rendu fictif de la séance"
# The same page by an address that redirects to it, and where a page now ends that once was at
# KNOWN.
MOVED = f"{KNOWN}-ancienne-adresse"
FINAL = f"{KNOWN}-v2"


async def already_there(
    site: Site,
    said: str,
    *,
    url: str = KNOWN,
    person: Person | None = None,
    visibility: Visibility = Visibility.PUBLIC,
    external_id: str | None = None,
    kind: SourceKind = SourceKind.PRESS_ARTICLE,
) -> Any:
    """A statement imported earlier by bot:an (curated layer), on the source at ``url``, made
    if none is there; its row."""
    async with site.uow() as uow:
        bot = await uow.users.get_by_handle("bot:an")
        assert bot is not None
        context = ChangeContext(author_id=bot.id, reason="test")
        source = await uow.sources.first_at_url(url)
        if source is None:
            source = await uow.sources.add(
                Source(
                    id=SourceId(uuid7()),
                    kind=kind,
                    canonical_url=url,
                    layer=DataLayer.CURATED,
                    origin=OriginKind.BULK_IMPORT,
                    title=RECORD_TITLE,
                    external_id=external_id,
                    license="all-rights-reserved",
                ),
                context,
            )
        imported = Contribution(
            id=ContributionId(uuid7()),
            contributor_id=bot.id,
            kind=ContributionKind.ADD_STATEMENT,
            payload={"text": said, "source": {"url": url}},
            created_at=NOW,
            status=ContributionStatus.PUBLISHED,
            decided_at=NOW,
        )
        await uow.contributions.add(imported)
        statement = await uow.statements.add(
            Statement(
                id=StatementId(uuid7()),
                source_id=source.id,
                person_id=(person or site.person).id,
                text=said,
                language="fr",
                layer=DataLayer.CURATED,
                verification_level=VerificationLevel.AUTO_VERIFIED,
                visibility=visibility,
                contribution_id=imported.id,
            ),
            context,
        )
        await uow.passages.replace_for_statement(statement.id, segment_statement(statement))
        await uow.commit()
    return await site.one("SELECT * FROM statement WHERE id = :id", id=statement.id)


async def duplicate_check(site: Site, contribution_id: ContributionId) -> Any:
    return await site.one(
        "SELECT result, details FROM verification_check"
        " WHERE contribution_id = :id AND kind = 'duplicate'",
        id=contribution_id,
    )


# S21-D11 (ADR-0034 point 7): words already public for the person on the same source are
# refused, whether a contribution or an import put them there, also when the address sent
# redirects to the page that holds them. The refused contribution writes nothing.
@pytest.mark.parametrize("earlier", ["contributed", "imported"])
async def test_a_duplicate_of_a_public_statement_is_refused(site: Site, earlier: str) -> None:
    html = article()
    fetcher = FakeFetcher({KNOWN: received(KNOWN, html), MOVED: received(KNOWN, html)})
    if earlier == "contributed":
        await site.submit()
        assert [c.outcome for c in await site.worker(fetcher).run_once()] == ["published"]
        [there] = await site.statements()
    else:
        whole = f"Le budget est voté. {ON_THE_PAGE} Nous tiendrons parole."
        there = await already_there(site, whole, external_id="CR-2026-17")
    contribution_id = await site.submit(MOVED, account=await site.add_account("dominique-t"))

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert await site.statements() == [there]
    check = await duplicate_check(site, contribution_id)
    assert (check.result, check.details) == (
        "fail",
        {"code": "already_present", "statements": [str(there.id)]},
    )
    contribution = await site.contribution(contribution_id)
    assert (contribution.status, contribution.decision_reason) == (
        "auto_rejected",
        "refused by its checks",
    )
    assert await site.rows("SELECT * FROM contribution_evidence") == []


# S21-E0 (ADR-0034 point 7): the same tweet is the same source by its id, whatever its address:
# its words, published when its account had another name (an address oEmbed no longer gives),
# sent again under any address of the tweet, are refused as already there.
@pytest.mark.parametrize(
    "sent",
    [
        f"https://x.com/{ACCOUNT}/status/{TWEET_ID}",
        f"https://twitter.com/Compte_Fictif/status/{TWEET_ID}",
        f"https://mobile.twitter.com/i/web/status/{TWEET_ID}?s=20",
        f"https://x.com/{ANOTHER_ACCOUNT}/status/{TWEET_ID}/photo/1",
    ],
)
async def test_a_tweet_already_there_under_another_address_is_refused(
    site: Site, sent: str
) -> None:
    there = await already_there(
        site,
        TWEETED,
        url=f"https://x.com/ancien_nom/status/{TWEET_ID}",
        external_id=TWEET_ID,
        kind=SourceKind.SOCIAL_POST,
    )
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site, sent)

    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: tweet()})).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert await site.statements() == [there]
    check = await duplicate_check(site, contribution_id)
    assert (check.result, check.details) == (
        "fail",
        {"code": "already_present", "statements": [str(there.id)]},
    )


# S21-E0 (ADR-0034 point 7): two tweets of one account are two sources, even with the same
# words: both are published.
async def test_two_tweets_of_one_account_never_collide(site: Site) -> None:
    other_id = "1890000000000000002"
    await site.x_accounts(checked=(ACCOUNT,))
    tweets = FakeTweets({TWEET_ID: tweet(), other_id: tweet(status_id=other_id)})
    first = await submit_tweet(site)
    second = await submit_tweet(
        site,
        f"https://x.com/{ACCOUNT}/status/{other_id}",
        account=await site.add_account("dominique-t"),
    )

    done = await site.worker(FakeFetcher(), tweets=tweets).run_once()

    assert done == [Checked(first, "published"), Checked(second, "published")]
    sources = await site.rows("SELECT external_id FROM source ORDER BY external_id")
    assert [row.external_id for row in sources] == [TWEET_ID, other_id]


# S21-D11 (ADR-0034 point 7): the same source is the one at the address sent or at the one the
# page ends at: words already public for the person at the address sent, on a page that now
# redirects elsewhere on its site, are refused too.
async def test_a_duplicate_at_the_address_sent_is_refused_after_a_redirection(site: Site) -> None:
    there = await already_there(site, f"Le budget est voté. {ON_THE_PAGE} Nous tiendrons parole.")
    fetcher = FakeFetcher({KNOWN: received(FINAL, article())})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert await site.statements() == [there]
    check = await duplicate_check(site, contribution_id)
    assert (check.result, check.details) == (
        "fail",
        {"code": "already_present", "statements": [str(there.id)]},
    )


# S21-D11 (ADR-0034 point 7, §11.5): the same words from another source are another statement:
# published, the duplicate check passed and stored.
async def test_the_same_words_from_another_source_are_published(site: Site) -> None:
    there = await already_there(site, ON_THE_PAGE, url=OTHER)
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "published")]
    published = await site.rows(
        "SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id
    )
    assert [row.text for row in published] == [ON_THE_PAGE]
    assert published[0].source_id != there.source_id
    assert ("duplicate", "pass", "no_duplicate") in await site.checks(contribution_id)


# S21-D11 (ADR-0034 points 7 and 12): words that overlap a statement of the person hidden or
# removed by moderation, on any source, or one of the source still held, wait for a moderator
# exactly as any other review does (same status, same reason, the copy kept); why stays in the
# check's details, with the statement it rests on, never in the contribution's record.
@pytest.mark.parametrize(
    ("visibility", "url", "reason"),
    [
        (Visibility.HIDDEN_MODERATED, OTHER, "moderated_overlap"),
        (Visibility.REMOVED_LEGAL, OTHER, "removed_legal_overlap"),
        (Visibility.HIDDEN_PENDING, KNOWN, "held_entry"),
    ],
)
async def test_words_overlapping_a_hidden_or_removed_statement_wait_like_any_other_review(
    site: Site, visibility: Visibility, url: str, reason: str
) -> None:
    overlapping = "Douze classes l'an prochain dans le canton voisin, peut-être."
    there = await already_there(site, overlapping, url=url, visibility=visibility)
    fetcher = FakeFetcher(
        {
            KNOWN: received(KNOWN, article()),
            UNKNOWN: received(UNKNOWN, article("Nous fermerons trois classes dans le canton.")),
        }
    )
    overlap = await site.submit()
    absent = await site.submit(UNKNOWN)  # held by its text check

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(overlap, "awaiting_review"), Checked(absent, "awaiting_review")]
    assert await site.statements() == [there]
    check = await duplicate_check(site, overlap)
    assert (check.result, check.details) == (
        "needs_review",
        {"code": "overlap", "reasons": [reason], "statements": [str(there.id)]},
    )
    held, other = await site.contribution(overlap), await site.contribution(absent)
    assert (held.status, held.decision_reason, held.decided_at) == (
        other.status,
        other.decision_reason,
        other.decided_at,
    )
    assert (await evidence(site, overlap)).final_url == KNOWN


# S21-D11 (ADR-0034 point 7; nothing lifts a moderation decision): words of the person that
# moderation removed or hid, fewer than four, sent again on another page with more words around
# them, wait for a moderator: their checks never publish them again.
@pytest.mark.parametrize("visibility", [Visibility.REMOVED_LEGAL, Visibility.HIDDEN_MODERATED])
async def test_short_words_moderation_took_away_wait_for_review_inside_a_longer_quote(
    site: Site, visibility: Visibility
) -> None:
    there = await already_there(site, "Douze classes !", url=OTHER, visibility=visibility)
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "awaiting_review")]
    assert await site.statements() == [there]
    check = await duplicate_check(site, contribution_id)
    assert (check.result, check.details["statements"]) == ("needs_review", [str(there.id)])


# S21-D12 (ADR-0034 point 7): another person's words on the same source wait for a moderator;
# the statement already there is not touched, and nothing is written for the other person.
async def test_two_persons_with_the_same_words_on_one_source_never_rewrite_each_other(
    site: Site,
) -> None:
    other = await site.add_person("Dominique Fictif", "Q999999902")
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    await site.submit()
    await site.worker(fetcher).run_once()
    [hers] = await site.statements()
    second = await site.submit(person=other, account=await site.add_account("dominique-t"))

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(second, "awaiting_review")]
    assert await site.statements() == [hers]  # the same row: not one field changed
    check = await duplicate_check(site, second)
    assert (check.result, check.details) == (
        "needs_review",
        {"code": "overlap", "reasons": ["other_person"], "statements": [str(hers.id)]},
    )


class DecidingSlowly(SqlUnitOfWork):
    """A unit of work that, once it holds the locks of a decision, stops before its commit until
    the test lets it go on: the decision is written, not yet seen by anyone else."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        reached: asyncio.Event,
        go: asyncio.Event,
    ) -> None:
        super().__init__(session_factory)
        self._reached, self._go = reached, go
        self._decides = False

    async def __aenter__(self) -> "DecidingSlowly":
        await super().__aenter__()
        hold = self.locks.hold

        async def held(keys: Sequence[str]) -> None:
            await hold(keys)
            self._decides = True

        self.locks.hold = held  # type: ignore[method-assign]  # the pause point
        return self

    async def commit(self) -> None:
        if self._decides:
            self._reached.set()
            await self._go.wait()
        await super().commit()


async def decision_locks_waited_for(site: Site) -> bool:
    """Whether a session comes to wait for an advisory lock (a decision's) within LOCK_WAIT_S."""
    try:
        async with asyncio.timeout(LOCK_WAIT_S):
            while True:
                await asyncio.sleep(0.02)
                waiting = await site.one(
                    "SELECT count(*) AS n FROM pg_stat_activity"
                    " WHERE datname = current_database()"
                    " AND wait_event_type = 'Lock' AND wait_event = 'advisory'"
                )
                if waiting.n:
                    return True
    except TimeoutError:
        return False


async def one_after_the_other(
    site: Site, fetcher: FakeFetcher, first: ContributionId, second: ContributionId
) -> list[Checked | None]:
    """Decide ``first`` up to its commit, its locks held; decide ``second`` until it waits for
    them; then let the first commit. What became of both, in that order."""
    reached, go = asyncio.Event(), asyncio.Event()
    slow = site.worker(
        fetcher,
        uow_factory=lambda: DecidingSlowly(site.session_factory, reached=reached, go=go),
    )
    deciding = asyncio.create_task(slow.check_next(skip={second}))
    await asyncio.wait_for(reached.wait(), timeout=LOCK_WAIT_S)
    waiting = asyncio.create_task(site.worker(fetcher).check_next(skip={first}))
    waited = await decision_locks_waited_for(site)
    go.set()
    done = await asyncio.wait_for(asyncio.gather(deciding, waiting), timeout=30)
    assert waited, "the second decision never waited for the locks of the first"
    return list(done)


# S21-D16 (ADR-0034 points 1 and 8): two contributions of one page nobody cited yet, decided at
# the same time: the second waits for the first's locks, then finds the source it made and
# points at it. One source, made once.
async def test_two_contributions_of_one_new_page_share_one_source(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article(also=SECOND_SAID))})
    first = await site.submit()
    second = await site.submit(said=SECOND_SAID, account=await site.add_account("dominique-t"))

    done = await one_after_the_other(site, fetcher, first, second)

    assert done == [Checked(first, "published"), Checked(second, "published")]
    statements = await site.statements()
    assert len(statements) == 2
    [source] = await site.rows("SELECT * FROM source")
    assert {row.source_id for row in statements} == {source.id}
    made = await site.rows("SELECT * FROM revision WHERE entity_type = 'source'")
    assert len(made) == 1


# S21 (ADR-0034 points 1 and 6): two contributions of two new pages of one registered
# publisher, decided at the same time: the second waits for the first's lock on the publisher,
# then finds the one it made. One publisher, made once; both published, no attempt spent.
async def test_two_new_pages_of_one_publisher_make_it_once(site: Site) -> None:
    fetcher = FakeFetcher(
        {KNOWN: received(KNOWN, article()), OTHER: received(OTHER, article(SECOND_SAID))}
    )
    first = await site.submit()
    second = await site.submit(OTHER, SECOND_SAID, account=await site.add_account("dominique-t"))

    done = await one_after_the_other(site, fetcher, first, second)

    assert done == [Checked(first, "published"), Checked(second, "published")]
    assert len(await site.rows("SELECT * FROM publisher")) == 1
    assert len(await site.rows("SELECT * FROM revision WHERE entity_type = 'publisher'")) == 1


# S21-D16 (ADR-0034 points 1 and 7): the same words sent twice and decided at the same time are
# published once: the second decision waits for the first's locks, then finds its statement.
async def test_two_identical_quotes_publish_once(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    first = await site.submit()
    second = await site.submit(account=await site.add_account("dominique-t"))

    done = await one_after_the_other(site, fetcher, first, second)

    assert done == [Checked(first, "published"), Checked(second, "auto_rejected")]
    [statement] = await site.statements()
    assert statement.contribution_id == first
    check = await duplicate_check(site, second)
    assert (check.result, check.details) == (
        "fail",
        {"code": "already_present", "statements": [str(statement.id)]},
    )


def in_turn(*answers: FetchedPage) -> Answer:
    """An address that answers each fetch with the next of ``answers``."""
    pending = list(answers)

    async def answer() -> FetchedPage:
        return pending.pop(0)

    return answer


# S21-D16 (ADR-0034 points 1 and 7): the locks of a decision hold the address sent as well as the
# one the page ends at. Two contributions sent to one address, the second's words holding the
# first's and adding some, the page redirecting by the second reading: the second waits for the
# first's decision, then sees its statement, and waits for a moderator.
async def test_words_around_a_statement_sent_to_one_address_wait_when_its_page_moves(
    site: Site,
) -> None:
    html = article(f"{ON_THE_PAGE} {SECOND_SAID}")
    fetcher = FakeFetcher({KNOWN: in_turn(received(KNOWN, html), received(FINAL, html))})
    first = await site.submit()
    second = await site.submit(
        said=f"{TYPED} {SECOND_SAID}", account=await site.add_account("dominique-t")
    )

    done = await one_after_the_other(site, fetcher, first, second)

    assert done == [Checked(first, "published"), Checked(second, "awaiting_review")]
    [statement] = await site.statements()
    assert statement.contribution_id == first
    check = await duplicate_check(site, second)
    assert (check.result, check.details["statements"]) == ("needs_review", [str(statement.id)])


# S21-D17 (ADR-0034 point 8): a source the public already sees never changes: a curated one
# with its own external id at the page's address keeps every field and its history; the
# contribution's statement only points at it.
async def test_a_contribution_never_changes_an_existing_source(site: Site) -> None:
    there = await already_there(
        site, "Le budget sera voté avant l'été, sans retard.", external_id="CR-2026-17"
    )
    before = await site.rows("SELECT * FROM source")
    history = await site.rows("SELECT * FROM revision WHERE entity_type = 'source'")
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "published")]
    [statement] = await site.rows(
        "SELECT * FROM statement WHERE contribution_id = :id", id=contribution_id
    )
    assert statement.source_id == there.source_id
    assert await site.rows("SELECT * FROM source") == before
    assert before[0].title == RECORD_TITLE
    assert await site.rows("SELECT * FROM revision WHERE entity_type = 'source'") == history


# --- The copies of the pages (ADR-0034 point 9) ---------------------------------------------------

RETENTION = timedelta(days=365)


async def purge(site: Site) -> None:
    """What `paroles ops purge` does at the site's clock: the rows past their retention, then
    the files nothing refers to any more, once a day old."""
    async with site.session_factory() as session:
        rows = await purge_snapshot_rows(session, before=site.clock() - RETENTION)
        await session.commit()
    FileSnapshotStore(site.folder).purge(
        referenced=rows.referenced, before=site.clock() - timedelta(days=1)
    )


# S21 (ADR-0034 point 9): a page whose copy expired and was removed is read again, with the very
# same bytes, by a contribution that is published: the copy kept again is referenced by a live
# archive of the source, and the next purge leaves it.
async def test_a_copy_kept_again_after_its_archive_expired_is_referenced(site: Site) -> None:
    html = article(also=SECOND_SAID)
    digest = hashlib.sha256(html.encode()).hexdigest()
    first = await site.submit()
    assert await site.worker(FakeFetcher({KNOWN: received(KNOWN, html)})).run_once() == [
        Checked(first, "published")
    ]
    site.clock.advance(days=366)
    await purge(site)
    assert site.files("kept") == []
    second = await site.submit(said=SECOND_SAID, account=await site.add_account("dominique-t"))
    fetcher = FakeFetcher({KNOWN: received(KNOWN, html, at=site.clock())})

    done = await site.worker(fetcher).run_once()
    site.clock.advance(days=2)
    await purge(site)

    assert done == [Checked(second, "published")]
    archives = await site.rows(
        "SELECT status, storage_key, captured_at FROM source_archive ORDER BY captured_at"
    )
    assert [tuple(row) for row in archives] == [
        ("expired", f"kept/{digest}.gz", NOW),
        ("ok", f"kept/{digest}.gz", NOW + timedelta(days=366)),
    ]
    assert [path.name for path in site.files("kept")] == [f"{digest}.gz"]


# --- What happens meanwhile ----------------------------------------------------------------------


def meanwhile(change: Callable[[], Awaitable[object]], answer: FetchedPage) -> Answer:
    """A fetch during which ``change`` is made and committed, before the page comes back."""

    async def fetch() -> FetchedPage:
        await change()
        return answer

    return fetch


async def nothing_was_decided(site: Site, contribution_id: ContributionId) -> None:
    assert await site.statements() == []
    assert await site.rows("SELECT * FROM source") == []
    assert await site.checks(contribution_id) == []
    assert await site.rows("SELECT * FROM contribution_evidence") == []
    assert site.files("staging") == site.files("kept") == []
    actions = await site.rows(
        "SELECT action FROM audit_event WHERE target_id = :id", id=contribution_id
    )
    assert [row.action for row in actions] == ["contribution.withdrawn"]


# S21-D14 (ADR-0034 point 1, ADR-0032 point 12): a contribution the checks took stays submitted
# until its decision: its contributor may still withdraw it, and the work done is thrown away,
# the copy of the page with it.
async def test_a_contribution_withdrawn_during_its_checks_stays_withdrawn_and_leaves_no_file(
    site: Site,
) -> None:
    contribution_id = await site.submit()
    contributions = Contributions(site.uow, max_quote_chars=3000, clock=site.clock)
    fetcher = FakeFetcher(
        {
            KNOWN: meanwhile(
                lambda: contributions.withdraw(site.account, contribution_id),
                received(KNOWN, article()),
            )
        }
    )

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "discarded")]
    assert (await site.contribution(contribution_id)).status == "withdrawn"
    await nothing_was_decided(site, contribution_id)
    assert ("contribution_check_discarded", {"contribution": str(contribution_id)}) in site.logged


# S21-D14 (ADR-0032 point 12): the deletion of the account withdraws what still waits, a
# contribution the checks took included; nothing of it is published.
async def test_a_contribution_whose_account_is_deleted_during_its_checks_is_not_published(
    site: Site,
) -> None:
    contribution_id = await site.submit()
    deletion = DeleteAccount(site.uow, secret=AUTH_SECRET)
    fetcher = FakeFetcher(
        {
            KNOWN: meanwhile(
                lambda: deletion.run(site.account.id, by=site.account.id),
                received(KNOWN, article()),
            )
        }
    )

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "discarded")]
    row = await site.contribution(contribution_id)
    assert (row.status, row.decision_reason) == ("withdrawn", "withdrawn: its account was deleted")
    await nothing_was_decided(site, contribution_id)


class Gate:
    """A point the test lets a worker past: ``reached`` once it is there, then it waits for
    ``go``."""

    def __init__(self) -> None:
        self.reached, self.go = asyncio.Event(), asyncio.Event()

    async def wait(self) -> None:
        self.reached.set()
        await self.go.wait()

    async def until_reached(self) -> None:
        await asyncio.wait_for(self.reached.wait(), timeout=LOCK_WAIT_S)


# S21 (ADR-0034 point 1): a worker whose lease ended while it read the page finds, at its
# decision, that its attempt is no longer the step's: another worker took the contribution
# again and still reads it. The first throws its work away; the second decides.
async def test_a_worker_whose_attempt_was_taken_again_throws_its_work_away(site: Site) -> None:
    first_read, second_read = Gate(), Gate()
    readings = iter((first_read, second_read))

    async def read() -> FetchedPage:
        await next(readings).wait()
        return received(KNOWN, article())

    fetcher = FakeFetcher({KNOWN: read})
    contribution_id = await site.submit()
    first = asyncio.create_task(site.worker(fetcher).check_next())
    await first_read.until_reached()
    site.clock.advance(minutes=15)  # its lease is over
    second = asyncio.create_task(site.worker(fetcher).check_next())
    await second_read.until_reached()

    first_read.go.set()
    first_done = await asyncio.wait_for(first, timeout=30)
    second_read.go.set()
    second_done = await asyncio.wait_for(second, timeout=30)

    assert first_done == Checked(contribution_id, "discarded")
    assert second_done == Checked(contribution_id, "published")
    assert (await step_of(site, contribution_id)).attempts == 2
    [statement] = await site.statements()
    assert statement.contribution_id == contribution_id


class ClaimingSlowly(SqlUnitOfWork):
    """A unit of work that stops before its commit until the test lets it go on."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], gate: Gate) -> None:
        super().__init__(session_factory)
        self._gate = gate

    async def commit(self) -> None:
        await self._gate.wait()
        await super().commit()


# S21 (ADR-0034 point 1, docs/03 §3.3.10): two workers that find the same contribution due at
# the same time: the claim reads it again once it holds the account, and only one takes it.
async def test_two_workers_find_one_contribution_and_one_takes_it(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()
    claim = Gate()
    unitsofwork = iter([ClaimingSlowly(site.session_factory, claim)])
    slow = site.worker(fetcher, uow_factory=lambda: next(unitsofwork, None) or site.uow())
    first = asyncio.create_task(slow.check_next())
    await claim.until_reached()  # claimed, not committed yet
    second = asyncio.create_task(site.worker(fetcher).check_next())
    await waiting_for_the_account(site.session_factory, 1)  # it found the contribution due

    claim.go.set()
    done = await asyncio.wait_for(asyncio.gather(first, second), timeout=30)

    assert done == [
        Checked(contribution_id, "published"),
        Checked(contribution_id, "discarded"),
    ]
    assert (await step_of(site, contribution_id)).attempts == 1
    assert fetcher.calls == [KNOWN]


async def free_to_lock(site: Site, contribution_id: ContributionId) -> bool:
    """Whether nobody holds the contribution: a lock taken without waiting, at once let go."""
    async with site.session_factory() as session:
        try:
            await session.execute(
                text("SELECT id FROM contribution WHERE id = :id FOR UPDATE NOWAIT"),
                {"id": contribution_id},
            )
        except DBAPIError:
            return False
        finally:
            await session.rollback()
    return True


# S21-D15 (the lock rule, ADR-0033 point 8; ADR-0034 point 1): the claim and the decision hold
# the account first, then the contribution: while a deletion holds the account, the worker
# waits for it and holds nothing of the contribution, so they never wait for each other.
async def test_the_claim_and_the_decision_hold_the_account_before_the_contribution(
    site: Site,
) -> None:
    reached, go = asyncio.Event(), asyncio.Event()

    async def paused() -> FetchedPage:
        reached.set()
        await go.wait()
        return received(KNOWN, article())

    contribution_id = await site.submit()
    worker = site.worker(FakeFetcher({KNOWN: paused}))
    async with site.session_factory() as deleting:
        hold = text("SELECT id FROM app_user WHERE id = :id FOR UPDATE")
        await deleting.execute(hold, {"id": site.account.id})
        work = asyncio.create_task(worker.run_once())
        await waiting_for_the_account(site.session_factory, 1)  # the claim
        claim_left_it_free = await free_to_lock(site, contribution_id)
        await deleting.rollback()

        await asyncio.wait_for(reached.wait(), timeout=LOCK_WAIT_S)  # claimed, fetching
        await deleting.execute(hold, {"id": site.account.id})
        go.set()
        await waiting_for_the_account(site.session_factory, 1)  # the decision
        decision_left_it_free = await free_to_lock(site, contribution_id)
        await deleting.rollback()

    done = await asyncio.wait_for(work, timeout=30)
    assert claim_left_it_free
    assert decision_left_it_free
    assert done == [Checked(contribution_id, "published")]


# --- What the worker leaves in the audit and the logs (ADR-0034 points 11 and 17) ----------------

# Words that would name the contributor or open something, written on the pages the worker reads
# and in what a failing fetch says. ASCII: the JSON logs escape accented letters.
CLUE = "cle-temoin-5f3a9c0d7e2b41a6"
SAID_ON_THE_PAGE = f"Article relu par camille-temoin, avec la cle {CLUE}."


def with_clues(html: str) -> str:
    """The page, with the contributor's handle and a secret-looking string in its article."""
    return html.replace("</article>", f"<p>{SAID_ON_THE_PAGE}</p></article>")


async def leaked(site: Site, said: str, witnesses: Sequence[str]) -> list[tuple[str, str]]:
    """Where a witness is found: in ``said`` (the logs), the audit, a step's last error or the
    details of a check."""
    audit = await site.rows("SELECT action, details::text AS details FROM audit_event")
    steps = await site.rows("SELECT last_error FROM pipeline_step")
    checks = await site.rows("SELECT details::text AS details FROM verification_check")
    where = {
        "logs": said,
        "audit": " ".join(f"{row.action} {row.details}" for row in audit),
        "steps": " ".join(str(row.last_error) for row in steps),
        "checks": " ".join(row.details for row in checks),
    }
    return [
        (place, witness[:12])
        for place, text_there in where.items()
        for witness in witnesses
        if witness.lower() in text_there.lower()
    ]


# S21-D19 (ADR-0034 point 11): every change of status the worker makes is in the audit, by no
# account, with what it went from and to, and nothing else; a withdrawal during the checks is the
# contributor's; a failed attempt changes no status and writes nothing there.
async def test_every_transition_is_in_the_audit_without_personal_data(site: Site) -> None:
    contributions = Contributions(site.uow, max_quote_chars=3000, clock=site.clock)
    gone = "https://www.journal-fictif.fr/politique/retire-pendant-la-lecture"
    fetcher = FakeFetcher(
        {
            KNOWN: received(KNOWN, with_clues(article())),
            UNKNOWN: received(UNKNOWN, with_clues(article("Nous fermerons trois classes."))),
            OTHER: UNAVAILABLE,
        }
    )
    published = await site.submit()
    held = await site.submit(UNKNOWN)
    refused = await site.sent_before_s21("https://x.com/compte_fictif")
    retried = await site.submit(OTHER)
    withdrawn = await site.submit(gone)
    fetcher.answers[gone] = meanwhile(
        lambda: contributions.withdraw(site.account, withdrawn), received(gone, article())
    )
    await site.worker(fetcher).run_once()
    unread = await site.submit(UNKNOWN, SECOND_SAID)
    await site.worker(fetcher, policy=RetryPolicy(max_attempts=1)).run_once()

    def moves(*statuses: str) -> list[tuple[str, None, dict[str, str]]]:
        return [
            (f"contribution.{after}", None, {"from": before, "to": after})
            for before, after in itertools.pairwise(statuses)
        ]

    expected = {
        published: moves("submitted", "auto_checking", "published"),
        held: moves("submitted", "auto_checking", "awaiting_review"),
        refused: moves("submitted", "auto_checking", "auto_rejected"),
        unread: moves("submitted", "auto_checking", "awaiting_review"),
        retried: [],
        withdrawn: [
            ("contribution.withdrawn", site.account.id, {"from": "submitted", "to": "withdrawn"})
        ],
    }
    for contribution_id, wanted in expected.items():
        found = await site.rows(
            "SELECT action, actor_id, details FROM audit_event"
            " WHERE target_type = 'contribution' AND target_id = :id ORDER BY created_at, id",
            id=contribution_id,
        )
        assert [(row.action, row.actor_id, row.details) for row in found] == wanted
    assert (await site.contribution(retried)).status == "submitted"
    witnesses = ("camille-temoin", CLUE, "journal-fictif", "blog-inconnu", "douze classes")
    assert await leaked(site, "", witnesses) == []


class Talkative(FakeFetcher):
    """The fetcher of a run of the command: it answers as set up, and is closed at the end."""

    async def aclose(self) -> None:
        return None


class TalkativeTweets(FakeTweets):
    """The reader of tweets of a run of the command: it answers as set up, and is closed at the
    end."""

    async def aclose(self) -> None:
        return None


async def says_everything(url: str) -> FetchedPage:
    raise RuntimeError(f"{url} camille-temoin {CLUE} {AUTH_SECRET}")


# S21-D19 (ADR-0034 point 17; the scan of S19, T48): a run of `paroles contributions work`, as
# production composes it (its logs at DEBUG, the pages read in a child process), over pages and
# a tweet that hold the contributor's handle and a secret-looking string, and a fetch that fails
# saying them: neither the logs, nor what the child writes, nor the audit, the steps or the
# checks hold the handle, the key, an address, an account on X, or a word of a page, of the
# tweet, of the answer of oEmbed or of the quote.
async def test_no_handle_text_or_key_reaches_the_logs_of_a_worker_run(
    site: Site,
    commands_use_test_database: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    site.clock.now = datetime.now(UTC)  # the command reads the real clock
    registry = tmp_path / "registry"
    registry.mkdir()
    (registry / "publishers.yaml").write_text(
        "publishers:\n  - {domain: journal-fictif.fr, name: Journal fictif, kind: media,"
        " trust_tier: identified_media}\n",
        encoding="utf-8",
    )
    fetcher = Talkative(
        {
            KNOWN: received(KNOWN, with_clues(article())),
            UNKNOWN: received(UNKNOWN, with_clues(article("Nous fermerons trois classes."))),
            OTHER: lambda: says_everything(OTHER),
        }
    )
    environment = commands_use_test_database
    environment.setenv("PAROLES_REGISTRY_DIR", str(registry))
    environment.setenv("PAROLES_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    environment.setenv("PAROLES_LOG_LEVEL", "DEBUG")
    environment.setattr("paroles.cli.contributions.guarded_fetcher", lambda *_a, **_k: fetcher)
    posted = tweet(f"{TWEETED} {SAID_ON_THE_PAGE}")
    tweets = TalkativeTweets({TWEET_ID: posted})
    environment.setattr("paroles.cli.contributions.x_oembed_reader", lambda *_a, **_k: tweets)
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_ids = [
        await site.submit(),
        await site.submit(UNKNOWN),
        await site.submit(OTHER),
        await site.sent_before_s21("https://x.com/compte_fictif"),
        await submit_tweet(site),
    ]
    capfd.readouterr()

    result = await asyncio.to_thread(CliRunner().invoke, cli, ["contributions", "work", "--once"])
    captured = capfd.readouterr()

    assert result.exit_code == 0, result.output
    assert "5 contributions checked" in result.output
    statuses = [(await site.contribution(each)).status for each in contribution_ids]
    assert statuses == ["published", "awaiting_review", "submitted", "auto_rejected", "published"]
    assert b"provider_name" in posted.answer
    said = result.output + captured.out + captured.err
    assert "contribution_checked" in said  # the logs were read
    assert "contribution_check_failed" in said
    assert "RuntimeError" in said  # what failed is named, not what it said
    witnesses = (
        "camille-temoin",
        CLUE,
        AUTH_SECRET,
        "journal-fictif",
        "blog-inconnu",
        "un-autre-article",
        "douze classes",
        "trois classes",
        "relu par",
        ACCOUNT,  # the account on X, in the tweet's address and in the answer of oEmbed
        TWEET_ID,
        "pic.twitter",  # the embed of the tweet
        "provider_name",  # the answer of oEmbed
    )
    assert await leaked(site, said, witnesses) == []


# --- From the form to the search (ADR-0034 point 19) ----------------------------------------------


# S21-D20 (ADR-0034 point 19): words sent through the API, published by the worker, then given
# their vectors as after an import (`paroles index embed`), are found by the person's search,
# both by their words and by their vector.
async def test_a_published_quote_is_found_by_the_search_both_ways(
    site: Site, migrated_url: str, app_url: str, hashing_embedder: Any
) -> None:
    mailer = RecordingMailer()
    async with account_api(migrated_url, app_url, mailer)() as client:
        await signed_up(
            client, mailer, email="dominique.temoin@example.org", handle="dominique-temoin"
        )
        sent = await client.post(
            "/v1/contributions",
            json={
                "kind": "add_statement",
                "version": 1,
                "person_id": str(site.person.id),
                "text": TYPED,
                "language": "fr",
                "source": {"url": KNOWN, "kind": "press_article"},
            },
        )
    assert sent.status_code == 201, sent.text
    site.clock.now = datetime.now(UTC)  # the API dates a contribution by the real clock
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})

    done = await site.worker(fetcher).run_once()
    embedder = hashing_embedder()
    await EmbedPassages(site.uow, embedder).run()
    hits = await SearchPassages(site.uow, embedder).run(
        site.person.id, "ouvrir douze classes dans le canton", SearchFilters(), limit=5
    )

    assert done == [Checked(ContributionId(UUID(sent.json()["id"])), "published")]
    [hit] = hits
    assert hit.passage.text == ON_THE_PAGE
    assert (hit.lexical_rank, hit.semantic_rank) == (1, 1)


# S21-E10 (ADR-0034 points 14 and 19): a tweet published by the worker, given its vectors as
# after an import, is found by the person's search; its card names X, links to the tweet on
# x.com and shows its day, to the day.
async def test_a_tweet_is_found_by_the_search_with_x_its_day_and_its_link(
    site: Site, hashing_embedder: Any
) -> None:
    await site.x_accounts(checked=(ACCOUNT,))
    contribution_id = await submit_tweet(site)
    done = await site.worker(FakeFetcher(), tweets=FakeTweets({TWEET_ID: tweet()})).run_once()

    embedder = hashing_embedder()
    await EmbedPassages(site.uow, embedder).run()
    hits = await SearchPassages(site.uow, embedder).run(
        site.person.id, "ouvrir douze classes dans le canton", SearchFilters(), limit=5
    )
    async with site.uow() as uow:
        cards = await uow.passages.cards([hit.passage.id for hit in hits])

    assert done == [Checked(contribution_id, "published")]
    [hit] = hits
    assert hit.passage.text == TWEETED
    card = cards[hit.passage.id]
    assert (card.source_kind, card.source_url, card.publisher, card.spoken) == (
        SourceKind.SOCIAL_POST,
        f"https://x.com/{ACCOUNT}/status/{TWEET_ID}",
        "X",
        "2025-02-13",
    )
    assert card.contributor == site.account.handle


# --- How the worker runs -------------------------------------------------------------------------


# ADR-0034 point 16: production reads a fetched page in a child process without network; the
# worker gets the same words from it.
async def test_the_production_reader_reads_the_page_in_a_child_process(site: Site) -> None:
    fetcher = FakeFetcher({KNOWN: received(KNOWN, article())})
    contribution_id = await site.submit()
    reader = ChildProcessReader(timeout_s=30)

    done = await site.worker(fetcher, reader=reader).run_once()

    assert done == [Checked(contribution_id, "published")]
    [statement] = await site.statements()
    assert statement.text == ON_THE_PAGE


# ADR-0034 point 1: without --once the worker checks until it is asked to stop (SIGTERM), then
# stops once the contribution it is checking is decided; the next one waits for the next run.
async def test_the_worker_stops_when_asked_once_the_current_one_is_decided(site: Site) -> None:
    stop = asyncio.Event()

    async def asked_to_stop() -> FetchedPage:
        stop.set()
        return received(KNOWN, article())

    first = await site.submit()
    second = await site.submit(OTHER)
    fetcher = FakeFetcher({KNOWN: asked_to_stop, OTHER: received(OTHER, article())})

    await asyncio.wait_for(site.worker(fetcher).run(stop=stop, idle_s=60), timeout=30)

    assert (await site.contribution(first)).status == "published"
    assert (await site.contribution(second)).status == "submitted"
    assert fetcher.calls == [KNOWN]


# ADR-0034 point 1: when nothing is due the worker waits, and a request to stop ends the wait.
async def test_an_idle_worker_stops_at_once_when_asked(site: Site) -> None:
    stop = asyncio.Event()
    worker = site.worker(FakeFetcher())
    running = asyncio.create_task(worker.run(stop=stop, idle_s=3600))
    await asyncio.sleep(0.2)

    stop.set()

    await asyncio.wait_for(running, timeout=5)


# S24-A3 (ADR-0035): a person proposed by a contributor waits for a moderator (S25); the worker
# has nothing to read for it and leaves it as it is.
async def test_the_worker_leaves_person_proposals_alone(site: Site) -> None:
    contributions = Contributions(site.uow, max_quote_chars=3000, clock=site.clock)
    proposed = await contributions.propose_person(
        site.account,
        PersonProposal(
            name="Paule Exemple",
            public_role="Maire de Village-Exemple depuis 2020.",
            source_url=KNOWN,
        ),
    )

    done = await site.worker(FakeFetcher({})).run_once()

    assert done == []
    view = await contributions.get(site.account, proposed.contribution.id)
    assert view.contribution.status.value == "submitted"
    assert view.attempts is None
