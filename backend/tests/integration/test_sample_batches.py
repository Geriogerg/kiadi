# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sample of a batch (roadmap S37, ADR-0037): the worker draws it at its first claim, reads
the source of each sampled line, one line per claim with its own retries, records what it found
on the batch, then sends the batch to a moderator. It never writes a statement. Fictional persons
and invented words only."""

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.test_verify_contributions import (
    ENGINE_VERSION,
    KNOWN,
    MEDIA,
    NOW,
    QID,
    FakeFetcher,
    Site,
    article,
    received,
)

from paroles.adapters.web.extraction import InProcessReader
from paroles.application.import_batches import ImportBatches
from paroles.application.sample_batches import SampleBatches, SampleOutcome
from paroles.domain.accounts import IMPORTER_ROLE
from paroles.domain.contribution import ContributionEvent
from paroles.domain.entry_format import EntryV1, Licence
from paroles.domain.enums import ContributionStatus
from paroles.domain.ids import ContributionId
from paroles.domain.import_batch import sample_lines
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.verification_queue import RetryPolicy
from paroles.ports.fetch import FetchFailure, FetchOutcome

pytestmark = pytest.mark.integration

SAID = [f"Nous ouvrirons {n} classes de plus dans le canton l'an prochain." for n in range(2, 8)]


def page(n: int) -> str:
    return f"{KNOWN}-{n}"


def an_entry(n: int, said: str | None = None) -> EntryV1:
    return EntryV1.model_validate(
        {
            "format": "paroles.statement/1",
            "person": {"wikidata_qid": QID},
            "text": said or SAID[n],
            "language": "fr",
            "source": {"url": page(n), "kind": "press_article", "license": "cc-by-4.0"},
            "attribution": {"method": "manual"},
            "provenance": {
                "adapter": "tableur-fictif",
                "adapter_version": "1",
                "retrieved_at": "2026-12-16T10:00:00+00:00",
            },
        }
    )


@pytest.fixture
async def site(session_factory: async_sessionmaker[AsyncSession], tmp_path: Any) -> Site:
    opened = await Site(session_factory, tmp_path / "snapshots").open()
    async with opened.uow() as uow:
        await uow.users.set_roles(opened.account.id, (IMPORTER_ROLE,))
        await uow.commit()
    return opened


async def uploaded(site: Site, count: int = 5) -> ContributionId:
    """A batch of ``count`` lines from the site's importer, as the upload stores it."""
    async with site.uow() as uow:
        found = await uow.users.get(site.account.id)
    assert found is not None
    batch = await ImportBatches(
        site.uow,
        publishers=RegisteredPublishers((MEDIA,)),
        max_quote_chars=3_000,
        max_entries=5_000,
        clock=site.clock,
    ).upload(
        found, licence=Licence.CC_BY_4_0, lines=[(n, an_entry(n)) for n in range(1, count + 1)]
    )
    return batch.contribution.id


def sampler(site: Site, fetcher: FakeFetcher, **options: Any) -> SampleBatches:
    settings: dict[str, Any] = {
        "policy": RetryPolicy(),
        "sample_size": 3,
        "work_timeout_s": 30.0,
    } | options
    return SampleBatches(
        site.uow,
        fetcher=fetcher,
        reader=InProcessReader(),
        publishers=RegisteredPublishers((MEDIA,)),
        engine_version=ENGINE_VERSION,
        clock=site.clock,
        log=site.log,
        **settings,
    )


def every_page(*, but: dict[int, Any] | None = None) -> FakeFetcher:
    answers: dict[str, Any] = {page(n): received(page(n), article(SAID[n])) for n in range(1, 6)}
    answers |= {page(n): answer for n, answer in (but or {}).items()}
    return FakeFetcher(answers)


async def sample_of(site: Site, batch_id: ContributionId) -> Any:
    return await site.one("SELECT seed, lines FROM batch_sample WHERE batch_id = :id", id=batch_id)


async def line_checks(site: Site, batch_id: ContributionId) -> dict[int, set[tuple[str, str]]]:
    rows = await site.rows(
        "SELECT kind, result, details FROM verification_check WHERE contribution_id = :id",
        id=batch_id,
    )
    found: dict[int, set[tuple[str, str]]] = {}
    for row in rows:
        found.setdefault(int(row.details["line"]), set()).add((row.kind, row.result))
    return found


# --- a41 ---------------------------------------------------------------------------------------


async def test_the_worker_draws_the_sample_checks_each_line_and_sends_the_batch_to_review(
    site: Site,
) -> None:
    batch_id = await uploaded(site)
    fetcher = every_page()

    done = await sampler(site, fetcher).run_once()

    seed, lines = await sample_of(site, batch_id)
    assert lines == list(sample_lines(seed, range(1, 6), 3))
    assert sorted(fetcher.calls) == sorted(page(n) for n in lines)
    assert [each.outcome for each in done] == [SampleOutcome.CHECKED] * 3 + [
        SampleOutcome.SENT_TO_REVIEW
    ]
    checks = await line_checks(site, batch_id)
    assert sorted(checks) == lines
    assert all(("text_match", "pass") in found for found in checks.values())
    batch = await site.contribution(batch_id)
    assert batch.status == ContributionStatus.AWAITING_REVIEW
    moves = await site.rows(
        "SELECT action, details FROM audit_event WHERE target_id = :id ORDER BY id", id=batch_id
    )
    assert [(row.action, row.details) for row in moves] == [
        ("contribution.auto_checking", {"from": "submitted", "to": "auto_checking"}),
        ("contribution.awaiting_review", {"from": "auto_checking", "to": "awaiting_review"}),
    ]
    # The sample is drawn once: the worker does it again for nothing.
    assert await sampler(site, fetcher).run_once() == []
    assert await sample_of(site, batch_id) == (seed, lines)


# --- a42 ---------------------------------------------------------------------------------------


async def test_a_contradicted_line_is_recorded_and_the_batch_still_waits_for_a_person(
    site: Site,
) -> None:
    batch_id = await uploaded(site)
    other_words = "Le conseil n'a pas encore décidé du nombre de classes."
    fetcher = every_page(but={2: received(page(2), article(other_words))})

    await sampler(site, fetcher, sample_size=5).run_once()

    checks = await line_checks(site, batch_id)
    assert ("text_match", "fail") in checks[2]
    assert all(("text_match", "pass") in checks[n] for n in (1, 3, 4, 5))
    assert (await site.contribution(batch_id)).status == ContributionStatus.AWAITING_REVIEW
    assert await site.statements() == []


# --- a43 ---------------------------------------------------------------------------------------


async def test_a_slow_or_unreadable_source_times_out_its_own_line_only(site: Site) -> None:
    batch_id = await uploaded(site)

    async def slow() -> Any:
        await asyncio.sleep(5)
        return received(page(3), article(SAID[3]))

    policy = RetryPolicy(max_attempts=2, backoff_s=(60,))
    fetcher = every_page(but={3: slow, 4: FetchFailure(FetchOutcome.TRANSIENT, "timeout")})
    work = sampler(site, fetcher, sample_size=5, work_timeout_s=0.5, policy=policy)

    first = await work.run_once()
    site.clock.advance(minutes=2)
    second = await work.run_once()
    site.clock.advance(minutes=2)
    third = await work.run_once()

    outcomes = [(each.line, each.outcome) for each in first]
    assert (3, SampleOutcome.RETRY) in outcomes
    assert sum(1 for _, outcome in outcomes if outcome is SampleOutcome.CHECKED) >= 3
    assert (3, SampleOutcome.NOT_CHECKED) in [(each.line, each.outcome) for each in second]
    assert [each.outcome for each in third] in ([SampleOutcome.SENT_TO_REVIEW], [])
    checks = await line_checks(site, batch_id)
    assert checks[3] == {("text_match", "needs_review")}
    assert (await site.contribution(batch_id)).status == ContributionStatus.AWAITING_REVIEW
    steps = await site.rows(
        "SELECT step, status, attempts FROM pipeline_step WHERE entity_id = :id ORDER BY step",
        id=batch_id,
    )
    assert {row.step for row in steps} == {f"sample:{n}" for n in range(1, 6)}
    assert all(row.status == "done" for row in steps)


# --- a44, a45 ------------------------------------------------------------------------------------


async def test_the_worker_writes_no_statement_for_a_batch(site: Site) -> None:
    await uploaded(site)

    await sampler(site, every_page(), sample_size=5).run_once()

    assert await site.statements() == []
    assert await site.rows("SELECT id FROM contribution WHERE batch_id IS NOT NULL") == []


@pytest.mark.parametrize("gone", ["withdrawn", "deleted"])
async def test_a_withdrawn_batch_or_one_of_a_deleted_account_is_not_checked(
    site: Site, gone: str
) -> None:
    batch_id = await uploaded(site)
    async with site.uow() as uow:
        if gone == "withdrawn":
            batch = await uow.contributions.get(batch_id)
            assert batch is not None
            await uow.contributions.set_status(batch.apply(ContributionEvent.WITHDRAW))
        else:
            account = await uow.users.get(site.account.id)
            assert account is not None
            await uow.users.anonymize(replace(account, handle="anonyme-1", deleted_at=NOW))
        await uow.commit()
    fetcher = every_page()

    assert await sampler(site, fetcher).run_once() == []
    assert fetcher.calls == []
    assert await site.rows("SELECT * FROM batch_sample") == []
