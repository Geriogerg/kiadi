# SPDX-License-Identifier: AGPL-3.0-or-later
"""Root Typer application (`paroles ...`)."""

import time
from importlib.metadata import version as package_version
from typing import Annotated

import structlog
import typer

from paroles.logging import configure_logging
from paroles.settings import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Maintainer command-line interface for paroles."""


@app.command()
def version() -> None:
    """Print the installed paroles version."""
    typer.echo(package_version("paroles"))


@app.command("worker-placeholder")
def worker_placeholder(
    interval: Annotated[float, typer.Option(min=0, help="Seconds between two log lines.")] = 30.0,
    max_ticks: Annotated[
        int | None, typer.Option(min=1, hidden=True, help="Stop after N lines (tests).")
    ] = None,
) -> None:
    """Stand in for the task worker until the queue exists: log "worker alive" periodically."""
    configure_logging(get_settings().log_level)
    logger = structlog.get_logger("paroles.worker")
    ticks = 0
    try:
        while max_ticks is None or ticks < max_ticks:
            logger.info("worker alive")
            ticks += 1
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("worker stopped")
