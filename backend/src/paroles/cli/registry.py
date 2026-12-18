# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registry commands (`paroles registry ...`)."""

import asyncio
from datetime import UTC, datetime, timedelta
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated

import httpx
import typer

from paroles.adapters.db.session import create_engine, create_session_factory
from paroles.adapters.db.unit_of_work import SqlUnitOfWork
from paroles.adapters.sources.registry_files import (
    PERSONS_FILE,
    PUBLISHERS_FILE,
    TOPICS_FILE,
    load_persons,
    load_publishers,
    load_topics,
)
from paroles.adapters.sources.wikidata import WikidataPersonDirectory
from paroles.application.registry import PersonSync, SyncAction, SyncReport, sync_registry
from paroles.domain.errors import DomainError, RegistryError
from paroles.domain.registry import RegistryPerson
from paroles.settings import Settings, get_settings

registry_app = typer.Typer(no_args_is_help=True, help="Registry of persons and publishers.")


@registry_app.callback()
def main() -> None:
    """Registry of persons and publishers."""


@registry_app.command()
def validate(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Folder of the registry files (default: from settings)."),
    ] = None,
) -> None:
    """Check persons.yaml, publishers.yaml and, if there is one, topics.yaml."""
    settings = get_settings()
    folder = directory or settings.registry_dir
    problems: list[str] = []

    try:
        persons = load_persons(folder / PERSONS_FILE)
    except RegistryError as exc:
        problems.extend(str(issue) for issue in exc.issues)
    else:
        in_scope = sum(person.in_mvp_scope for person in persons)
        typer.echo(f"{PERSONS_FILE}: {len(persons)} persons, {in_scope} in MVP scope")

    try:
        publishers = load_publishers(folder / PUBLISHERS_FILE)
    except RegistryError as exc:
        problems.extend(str(issue) for issue in exc.issues)
    else:
        typer.echo(f"{PUBLISHERS_FILE}: {len(publishers)} publishers")

    if not (folder / TOPICS_FILE).exists():
        typer.echo(f"{TOPICS_FILE}: absent, no topic is defined")
    else:
        try:
            topics = load_topics(folder / TOPICS_FILE)
        except RegistryError as exc:
            problems.extend(str(issue) for issue in exc.issues)
        else:
            typer.echo(f"{TOPICS_FILE}: {len(topics)} topics")

    if problems:
        for problem in problems:
            typer.echo(problem, err=True)
        typer.echo(f"{len(problems)} problem(s) found.", err=True)
        raise typer.Exit(code=1)
    typer.echo("The registry is valid.")


async def _sync(
    settings: Settings, persons: tuple[RegistryPerson, ...], *, dry_run: bool, refresh: bool
) -> SyncReport:
    # An import like any other: it goes through contributions and revisions, as the
    # restricted application role.
    engine = create_engine(settings)
    user_agent = f"paroles/{package_version('paroles')} (+{settings.contact_url})"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0)) as client:
            directory = WikidataPersonDirectory(
                client,
                user_agent=user_agent,
                endpoint=settings.wikidata_endpoint,
                cache_dir=settings.cache_dir / "wikidata",
                cache_ttl=timedelta(hours=0 if refresh else settings.wikidata_cache_ttl_hours),
            )
            return await sync_registry(
                persons,
                directory=directory,
                uow=SqlUnitOfWork(create_session_factory(engine)),
                now=lambda: datetime.now(UTC),
                dry_run=dry_run,
            )
    finally:
        await engine.dispose()


def _accounts(result: PersonSync) -> str:
    """The accounts on X a sync adds and removes, checked ones first (empty: none)."""
    parts = [
        f"{label}: " + " ".join([*(f"+@{h}" for h in c.added), *(f"-@{h}" for h in c.removed)])
        for label, c in (("X", result.x_accounts), ("X by Wikidata", result.x_accounts_wikidata))
        if c.added or c.removed
    ]
    return f" ({'; '.join(parts)})" if parts else ""


def sync_line(result: PersonSync) -> str:
    """One line of the report of ``registry sync`` for a person created or changed."""
    text = f"{result.action.value:<10} {result.qid:<10} {result.display_name}"
    if result.action is SyncAction.CREATED:
        return f"{text} ({result.affiliations} affiliations){_accounts(result)}"
    if result.action is SyncAction.UPDATED or result.changed_fields:
        text = f"{text}: {', '.join(result.changed_fields)}"
        if "affiliations" in result.changed_fields:
            text += f" (+{result.affiliations_added} -{result.affiliations_removed})"
        text += _accounts(result)
    return text


@registry_app.command()
def sync(
    directory: Annotated[
        Path | None,
        typer.Option("--dir", help="Folder of the registry files (default: from settings)."),
    ] = None,
    *,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would change; write nothing.")
    ] = False,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Ask Wikidata again instead of using the cache.")
    ] = False,
) -> None:
    """Create or update the persons of persons.yaml, completed with Wikidata."""
    settings = get_settings()
    folder = directory or settings.registry_dir
    try:
        persons = load_persons(folder / PERSONS_FILE)
        report = asyncio.run(_sync(settings, persons, dry_run=dry_run, refresh=refresh))
    except RegistryError as exc:
        for issue in exc.issues:
            typer.echo(str(issue), err=True)
        raise typer.Exit(code=1) from None
    except DomainError as exc:
        typer.echo(f"Sync failed, nothing was written: {exc}", err=True)
        raise typer.Exit(code=1) from None

    if report.dry_run:
        typer.echo("Dry run: nothing is written.")
    for result in report.results:
        if result.action is not SyncAction.UNCHANGED:
            typer.echo(sync_line(result))
    typer.echo(
        "Summary: " + ", ".join(f"{report.count(action)} {action.value}" for action in SyncAction)
    )
    if report.count(SyncAction.NOT_FOUND):
        typer.echo("Some QIDs have no Wikidata item: check them in persons.yaml.", err=True)
        raise typer.Exit(code=1)
