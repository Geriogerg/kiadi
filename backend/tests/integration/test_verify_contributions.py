# SPDX-License-Identifier: AGPL-3.0-or-later
"""The checks of the contributions S20 leaves waiting (roadmap S21, ADR-0034 points 1, 3, 4, 5,
8, 9 and 17): the worker reads the source, finds the words or not, keeps a copy of the page,
and publishes, refuses or holds the contribution for review.

No network: a fake fetcher answers per address and counts its calls; pages are read in this
process (one test reads through the production reader, in a child process). A fake clock.
Fictional persons, accounts, sites and pages; invented words only.
"""

import asyncio
import gzip
import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.web.extraction import ChildProcessReader, InProcessReader
from paroles.application.accounts import DeleteAccount
from paroles.application.contributions import Contributions
from paroles.application.entry_writer import EntryWriter
from paroles.application.seed import seed_bot_users
from paroles.application.verify_contributions import Checked, VerifyContributions
from paroles.domain.contribution_entry import MediaSpan, StatementProposal
from paroles.domain.contributor_tier import TierRule
from paroles.domain.entities import AppUser, Person
from paroles.domain.enums import (
    DataLayer,
    PersonKind,
    PersonStatus,
    PublisherKind,
    SourceKind,
    TrustTier,
    UserKind,
)
from paroles.domain.ids import ContributionId, PersonId, UserId, uuid7
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.registry import RegistryPublisher
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchedPage, FetchFailure, FetchOutcome
from paroles.ports.page_reader import PageReader
from paroles.ports.repositories import ChangeContext

from .conftest import AUTH_SECRET, LOCK_WAIT_S, waiting_for_the_account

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
KNOWN = "https://www.journal-fictif.fr/politique/lycees-douze-classes"
UNKNOWN = "https://blog-inconnu.fr/billets/lycees"
TITLE = "Lycées : douze classes de plus"
MEDIA = RegistryPublisher(
    domain="journal-fictif.fr",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
)
FILLER = "".join(
    f"<p>Le conseil régional a examiné le budget des lycées pendant toute la matinée, "
    f"chapitre après chapitre, sans incident notable (paragraphe {n}).</p>"
    for n in range(1, 9)
)


def article(said: str = ON_THE_PAGE, *, title: str = TITLE) -> str:
    """A page of a fictional newspaper: an article long enough to be read in full, ``said``
    between quotation marks, a comments section."""
    return f"""<!doctype html><html lang="fr"><head><title>{title}</title></head><body>
<header><nav><a href="/">Accueil</a> <a href="/politique">Politique</a></nav></header>
<main><article><h1>{title}</h1>
<p>La présidente a tranché devant les élus. « {said} » Elle a quitté la salle.</p>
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


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def received(url: str, html: str, *, at: datetime = NOW) -> FetchedPage:
    return FetchedPage(
        final_url=url,
        status=200,
        content_type="text/html",
        text=html,
        body=html.encode(),
        fetched_at=at,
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
            await uow.commit()
        return self

    async def submit(
        self,
        url: str = KNOWN,
        said: str = TYPED,
        *,
        kind: SourceKind = SourceKind.PRESS_ARTICLE,
        account: AppUser | None = None,
        timestamp: MediaSpan | None = None,
    ) -> ContributionId:
        """A contribution as the site's form sends it, waiting for its checks."""
        contributions = Contributions(self.uow, max_quote_chars=3000, clock=self.clock)
        view = await contributions.submit(
            account or self.account,
            person_id=self.person.id,
            proposal=StatementProposal(
                text=said, language="fr", source_url=url, source_kind=kind, timestamp=timestamp
            ),
        )
        return view.contribution.id

    def log(self, event: str, /, **fields: Any) -> None:
        self.logged.append((event, fields))

    def worker(
        self, fetcher: FakeFetcher, *, reader: PageReader | None = None, **options: Any
    ) -> VerifyContributions:
        settings: dict[str, Any] = {
            "policy": RetryPolicy(),
            "tier_rule": TierRule(),
            "work_timeout_s": 30.0,
        } | options
        return VerifyContributions(
            self.uow,
            fetcher=fetcher,
            reader=reader or InProcessReader(),
            snapshots=FileSnapshotStore(self.folder),
            publishers=RegisteredPublishers((MEDIA,)),
            writer=EntryWriter(publishers={MEDIA.domain: MEDIA}),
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
    newcomer = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="dominique-temoin", created_at=site.clock()
    )
    async with site.uow() as uow:
        await uow.users.add(newcomer)
        await uow.commit()
    fetcher = FakeFetcher({UNKNOWN: received(UNKNOWN, EMPTY_PAGE, at=site.clock())})
    from_regular = await site.submit(UNKNOWN)
    from_new = await site.submit(UNKNOWN, account=newcomer)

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
    contribution_id = await site.submit("https://x.com/compte_fictif")

    done = await site.worker(fetcher).run_once()

    assert done == [Checked(contribution_id, "auto_rejected")]
    assert fetcher.calls == []
    assert ("schema_valid", "fail", "x_address_not_a_tweet") in await site.checks(contribution_id)
    assert await site.statements() == []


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
