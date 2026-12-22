# SPDX-License-Identifier: AGPL-3.0-or-later
"""The loop of the worker (`paroles contributions work`): the checks of the contributions
(S21), then the samples of the batches (S37), until it is asked to stop."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol


class WorkLog(Protocol):
    """Where the worker says what it did: an event and fixed fields (ids, codes, counts)."""

    def __call__(self, event: str, /, **fields: str | int) -> None: ...


def silent(event: str, /, **fields: str | int) -> None:
    """A log that says nothing."""


async def run_jobs(
    jobs: Sequence[Callable[[], Awaitable[object | None]]],
    *,
    stop: asyncio.Event,
    idle_s: float,
    log: WorkLog = silent,
) -> None:
    """Run ``jobs`` until ``stop`` is set, which ends the loop once the current job is done.
    Each turn takes the first job that has work (one that returns something), from the first
    again; when none has, or after an error (of the database), it waits ``idle_s``."""
    while not stop.is_set():
        worked = False
        try:
            for job in jobs:
                if await job() is not None:
                    worked = True
                    break
        except Exception as error:
            log("worker_error", error=type(error).__name__)
        if not worked:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), idle_s)
