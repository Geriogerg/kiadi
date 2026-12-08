# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adapter commands (`paroles adapt ...`): a source in, entries of paroles.statement/1 out.

An adapter never writes to the database (ADR-0011): it reads, at most, which persons exist, and
writes a JSON Lines file that `paroles import` then validates and imports.
"""

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.an_syceron import SyceronAdapter
from paroles.domain.entities import Person
from paroles.domain.errors import DomainError
from paroles.settings import Settings, get_settings

adapt_app = typer.Typer(no_args_is_help=True, help="Convert a source into entries to import.")


@adapt_app.callback()
def main() -> None:
    """Convert a source into entries to import."""


async def _speakers(settings: Settings) -> Mapping[str, Person]:
    engine = create_engine(settings)
    try:
        async with SqlUnitOfWork(create_session_factory(engine)) as uow:
            return await uow.persons.by_actor_ref()
    finally:
        await engine.dispose()


def _retrieved_at(archive: Path, given: datetime | None) -> datetime:
    if given is None:
        # When the archive was downloaded: its modification time.
        return datetime.fromtimestamp(archive.stat().st_mtime, tz=UTC)
    return given if given.tzinfo is not None else given.replace(tzinfo=UTC)


@adapt_app.command("an")
def assemblee_nationale(
    archive: Annotated[
        Path,
        typer.Option(
            "--zip", exists=True, dir_okay=False, help="syseron.xml.zip of one legislature."
        ),
    ],
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="JSON Lines to write.")],
    retrieved_at: Annotated[
        datetime | None,
        typer.Option(
            "--retrieved-at",
            formats=["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"],
            help="When the archive was downloaded (default: its modification time).",
        ),
    ] = None,
) -> None:
    """Assemblée nationale plenary records (Syceron) to paroles.statement/1 entries."""
    settings = get_settings()
    try:
        speakers = asyncio.run(_speakers(settings))
        adapter = SyceronAdapter(speakers, retrieved_at=_retrieved_at(archive, retrieved_at))
        out.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with out.open("w", encoding="utf-8", newline="\n") as stream:
            for entry in adapter.archive(archive):
                stream.write(json.dumps(entry.to_json_dict(), ensure_ascii=False) + "\n")
                count += 1
    except DomainError as exc:
        typer.echo(f"Conversion stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    report = adapter.report
    typer.echo(f"{report.sittings} sittings, {count} statements written to {out}")
    for qid, statements in sorted(report.entries_by_person.items()):
        typer.echo(f"  {qid}: {statements}")
    skipped = sum(report.skipped_speakers.values())
    typer.echo(
        f"Speakers not in the registry: {len(report.skipped_speakers)} "
        f"({skipped} statements skipped)"
    )
    mismatched = sum(report.name_mismatches.values())
    typer.echo(
        f"Speaker names not those of the registry: {len(report.name_mismatches)} "
        f"({mismatched} statements skipped)"
    )
    for (actor, label), statements in sorted(report.name_mismatches.items()):
        typer.echo(f"  {actor} named {label!r}: {statements}")
    typer.echo(
        f"Statements under 10 words: {report.short_statements}; "
        f"invisible characters removed: {report.removed_characters}"
    )
