# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data commands: the entry format paroles.statement/1, import and export (ADR-0011).

`paroles import` is the only way statements enter the database; it is for the maintainer, with a
bot account, until V2. The file is validated whole before anything is written.
"""

import asyncio
import json
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated, Any

import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.jsonl_reader import ReadLimits, iter_entries, validate_file
from paroles.adapters.sources.registry_files import PUBLISHERS_FILE, load_publishers
from paroles.application.export_statements import ExportStatements
from paroles.application.import_statements import ImportReport, ImportStatements
from paroles.application.segment_statements import SegmentReport, SegmentStatements
from paroles.domain.entry_format import EntryError, json_schema_text
from paroles.domain.errors import DomainError, RegistryError
from paroles.settings import Settings, get_settings

data_app = typer.Typer(no_args_is_help=True, help="Entry format, import and export of statements.")


@data_app.callback()
def main() -> None:
    """Entry format, import and export of statements."""


@data_app.command()
def schema() -> None:
    """Print the JSON Schema of the entry format (published as docs/schemas/statement-1.json)."""
    typer.echo(json_schema_text(), nl=False)


def _limits(settings: Settings) -> ReadLimits:
    return ReadLimits(
        max_line_bytes=settings.import_max_line_bytes,
        max_text_chars=settings.import_max_text_chars,
        max_depth=settings.import_max_depth,
        max_file_bytes=settings.import_max_file_bytes,
    )


def _refuse(errors: list[EntryError] | tuple[EntryError, ...], *, truncated: bool = False) -> None:
    for error in errors:
        typer.echo(str(error), err=True)
    more = "at least " if truncated else ""
    typer.echo(f"{more}{len(errors)} errors: nothing was imported.", err=True)
    raise typer.Exit(code=1)


def _importer(settings: Settings, engine: Any) -> ImportStatements:
    publishers = load_publishers(settings.registry_dir / PUBLISHERS_FILE)
    return ImportStatements(
        lambda: SqlUnitOfWork(create_session_factory(engine)),
        publishers={publisher.domain: publisher for publisher in publishers},
        now=lambda: datetime.now(UTC),
        engine_version=package_version("paroles"),
    )


async def _import(
    settings: Settings, path: Path, limits: ReadLimits, *, contributor: str, dry_run: bool
) -> tuple[list[EntryError], ImportReport | None]:
    engine = create_engine(settings)
    try:
        importer = _importer(settings, engine)
        errors = await importer.preflight(iter_entries(path, limits))
        if errors or dry_run:
            return errors, None
        return [], await importer.run(iter_entries(path, limits), contributor_handle=contributor)
    finally:
        await engine.dispose()


def import_entries(
    path: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, readable=True, help="JSON Lines file."),
    ],
    *,
    contributor: Annotated[
        str, typer.Option("--as", help="Bot account that imports (bot:an, bot:podcast...).")
    ],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Validate the file and the persons; write nothing.")
    ] = False,
) -> None:
    """Import a file of paroles.statement/1 entries (maintainer only, ADR-0011)."""
    settings = get_settings()
    limits = _limits(settings)
    checked = validate_file(path, limits)
    if not checked.is_valid:
        _refuse(checked.errors, truncated=checked.truncated)
    try:
        errors, report = asyncio.run(
            _import(settings, path, limits, contributor=contributor, dry_run=dry_run)
        )
    except RegistryError as exc:
        for issue in exc.issues:
            typer.echo(str(issue), err=True)
        raise typer.Exit(code=1) from None
    except DomainError as exc:
        typer.echo(f"Import stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    if errors:
        _refuse(errors)
    if report is None:
        typer.echo(f"{checked.entries} entries are valid; nothing was written (--dry-run).")
        return
    typer.echo(
        f"{report.entries} entries: {report.created} created, {report.unchanged} unchanged, "
        f"{report.revised} revised, {report.held_for_review} held for review, "
        f"{report.rejected} rejected, "
        f"{report.withheld} withheld (removed for a legal reason, or contributed)"
    )


async def _export(settings: Settings, out: Path) -> int:
    engine = create_engine(settings)
    try:
        exporter = ExportStatements(lambda: SqlUnitOfWork(create_session_factory(engine)))
        with out.open("w", encoding="utf-8", newline="\n") as stream:

            def write(entry: dict[str, Any]) -> None:
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

            return await exporter.run(write)
    finally:
        await engine.dispose()


def export_entries(
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="JSON Lines file to write.")],
) -> None:
    """Export the public statements as paroles.statement/1 entries."""
    settings = get_settings()
    try:
        count = asyncio.run(_export(settings, out))
    except DomainError as exc:
        typer.echo(f"Export stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"{count} statements exported to {out}")


async def _segment(settings: Settings) -> SegmentReport:
    engine = create_engine(settings)
    try:
        return await SegmentStatements(lambda: SqlUnitOfWork(create_session_factory(engine))).run()
    finally:
        await engine.dispose()


def segment_statements() -> None:
    """Cut into passages the statements without passages of the current rules (S06).

    The import cuts the statements it writes; this catches up the others (statements imported
    before segmentation, passages cut by older rules). Run again, it continues where it stopped.
    """
    settings = get_settings()
    try:
        report = asyncio.run(_segment(settings))
    except DomainError as exc:
        typer.echo(f"Segmentation stopped: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"{report.statements} statements cut into {report.passages} passages")
