# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles contributions …`: the worker that checks the contributions (roadmap S21, ADR-0034).

`work` reads the source of each contribution that waits, then publishes, refuses or holds it for
review (``application.verify_contributions``); then the sources of the lines it samples of each
batch of entries that waits, before a moderator decides the batch (S37,
``application.sample_batches``). It runs as the application role, like the API,
with the page fetcher, the reader of tweets (oEmbed) and the page reader of production; it is
the composition root of the worker.
"""

import asyncio
import signal
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from typing import Annotated, Any

import structlog
import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.adapters.sources.registry_files import PUBLISHERS_FILE, load_publishers
from paroles.adapters.web.extraction import page_reader
from paroles.adapters.web.fetch import guarded_fetcher
from paroles.adapters.web.x_oembed import x_oembed_reader
from paroles.application.entry_writer import EntryWriter
from paroles.application.sample_batches import SampleBatches, Sampled, SampleOutcome
from paroles.application.verify_contributions import Checked, VerifyContributions
from paroles.application.worker_loop import run_jobs
from paroles.domain.errors import ConfigurationError, RegistryError
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.verification_queue import RetryPolicy
from paroles.logging import configure_logging
from paroles.settings import Settings, get_settings

contributions_app = typer.Typer(
    no_args_is_help=True, help="The checks of the contributions that wait (S21)."
)

logger = structlog.get_logger("paroles.worker")


def _log(event: str, /, **fields: str | int) -> None:
    logger.info(event, **fields)


def _workers(
    settings: Settings, uow_factory: Any, fetcher: Any, tweets: Any
) -> tuple[VerifyContributions, SampleBatches]:
    """The workers the settings describe: of the contributions, of the batches."""
    publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    reader = page_reader(settings)
    policy = RetryPolicy(lease_s=settings.worker_lease_s, max_attempts=settings.worker_max_attempts)
    # The reading of a page has its own limit, in its child process; a tweet's words are read in
    # this one, and its oEmbed answer within worker_work_timeout_s.
    work_timeout_s = settings.worker_work_timeout_s + settings.extraction_timeout_s
    engine_version = package_version("paroles")
    verifier = VerifyContributions(
        uow_factory,
        fetcher=fetcher,
        tweets=tweets,
        reader=reader,
        snapshots=FileSnapshotStore(settings.snapshot_dir),
        publishers=RegisteredPublishers(publishers),
        writer=EntryWriter(publishers={publisher.domain: publisher for publisher in publishers}),
        policy=policy,
        tier_rule=settings.tier_rule,
        work_timeout_s=work_timeout_s,
        engine_version=engine_version,
        clock=lambda: datetime.now(UTC),
        log=_log,
    )
    sampler = SampleBatches(
        uow_factory,
        fetcher=fetcher,
        reader=reader,
        publishers=RegisteredPublishers(publishers),
        policy=policy,
        sample_size=settings.import_sample_size,
        work_timeout_s=work_timeout_s,
        engine_version=engine_version,
        clock=lambda: datetime.now(UTC),
        log=_log,
    )
    return verifier, sampler


async def _work(
    settings: Settings, *, once: bool, interval_s: float
) -> tuple[list[Checked], list[Sampled]]:
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    fetcher = guarded_fetcher(settings)
    tweets = x_oembed_reader(settings)
    try:
        verifier, sampler = _workers(settings, lambda: SqlUnitOfWork(sessions), fetcher, tweets)
        if once:
            return await verifier.run_once(), await sampler.run_once()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for stopping in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(stopping, stop.set)
        _log("worker_started")
        await run_jobs(
            (verifier.check_next, sampler.sample_next), stop=stop, idle_s=interval_s, log=_log
        )
        _log("worker_stopped")
        return [], []
    finally:
        await tweets.aclose()
        await fetcher.aclose()
        await engine.dispose()


def _summary(checked: list[Checked]) -> str:
    if not checked:
        return "No contribution to check."
    counts = Counter(str(each.outcome) for each in checked)
    parts = ", ".join(f"{count} {outcome}" for outcome, count in sorted(counts.items()))
    return f"{len(checked)} contributions checked: {parts}."


_SAMPLED = {
    SampleOutcome.CHECKED: "lines checked",
    SampleOutcome.RETRY: "lines to try again",
    SampleOutcome.NOT_CHECKED: "lines past their attempts",
    SampleOutcome.SENT_TO_REVIEW: "sent to review",
    SampleOutcome.DISCARDED: "discarded",
}


def _batches_summary(sampled: list[Sampled]) -> str:
    if not sampled:
        return "No batch to sample."
    counts = Counter(each.outcome for each in sampled)
    parts = ", ".join(
        f"{counts[outcome]} {_SAMPLED[outcome]}" for outcome in _SAMPLED if counts[outcome]
    )
    return f"Batches: {parts}."


@contributions_app.command()
def work(
    *,
    once: Annotated[
        bool,
        typer.Option(
            "--once", help="Check every contribution and sampled line due now, then stop."
        ),
    ] = False,
    interval: Annotated[
        float | None,
        typer.Option(
            min=0.1, help="Seconds to wait when none is due (PAROLES_WORKER_IDLE_INTERVAL_S)."
        ),
    ] = None,
) -> None:
    """Check the contributions that wait: read each source, then publish, refuse or hold it
    for review; then read the sampled lines of each batch of entries that waits, and send the
    batch to a moderator once its sample is checked. Without --once, runs until SIGTERM or
    Ctrl-C, which stop it once what it checks is decided."""
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        checked, sampled = asyncio.run(
            _work(
                settings,
                once=once,
                interval_s=settings.worker_idle_interval_s if interval is None else interval,
            )
        )
    except (ConfigurationError, RegistryError) as exc:
        typer.echo(f"The worker did not start: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if once:
        typer.echo(_summary(checked))
        typer.echo(_batches_summary(sampled))
