# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data commands (`paroles data ...`): the entry format paroles.statement/1 (ADR-0011)."""

import typer

from paroles.domain.entry_format import json_schema_text

data_app = typer.Typer(no_args_is_help=True, help="Entry format, import and export of statements.")


@data_app.callback()
def main() -> None:
    """Entry format, import and export of statements."""


@data_app.command()
def schema() -> None:
    """Print the JSON Schema of the entry format (published as docs/schemas/statement-1.json)."""
    typer.echo(json_schema_text(), nl=False)
