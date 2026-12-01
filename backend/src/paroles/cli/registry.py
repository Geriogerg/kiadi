# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registry commands (`paroles registry ...`)."""

from pathlib import Path
from typing import Annotated

import typer

from paroles.adapters.sources.registry_files import (
    PERSONS_FILE,
    PUBLISHERS_FILE,
    load_persons,
    load_publishers,
)
from paroles.domain.errors import RegistryError
from paroles.domain.registry import balance_shortfalls, family_counts
from paroles.settings import get_settings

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
    """Check persons.yaml and publishers.yaml: fields, duplicates and the balance grid."""
    settings = get_settings()
    folder = directory or settings.registry_dir
    minimum = settings.registry_min_persons_per_family
    problems: list[str] = []

    try:
        persons = load_persons(folder / PERSONS_FILE)
    except RegistryError as exc:
        problems.extend(str(issue) for issue in exc.issues)
    else:
        counts = family_counts(persons)
        in_scope = sum(counts.values())
        typer.echo(f"{PERSONS_FILE}: {len(persons)} persons, {in_scope} in MVP scope")
        for family, count in counts.items():
            typer.echo(f"  {family.value}: {count}")
        problems.extend(
            f"{(folder / PERSONS_FILE).as_posix()}: family {shortfall.family.value}: "
            f"{shortfall.count} in MVP scope, the minimum is {shortfall.minimum}"
            for shortfall in balance_shortfalls(persons, minimum)
        )

    try:
        publishers = load_publishers(folder / PUBLISHERS_FILE)
    except RegistryError as exc:
        problems.extend(str(issue) for issue in exc.issues)
    else:
        typer.echo(f"{PUBLISHERS_FILE}: {len(publishers)} publishers")

    if problems:
        for problem in problems:
            typer.echo(problem, err=True)
        typer.echo(f"{len(problems)} problem(s) found.", err=True)
        raise typer.Exit(code=1)
    typer.echo("The registry is valid.")
