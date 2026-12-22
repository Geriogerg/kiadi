# SPDX-License-Identifier: AGPL-3.0-or-later
"""The loop of `paroles contributions work` (S21, S37): the checks of the contributions first,
then the samples of the batches; a rest when neither has work, or after an error."""

import asyncio

from paroles.application.worker_loop import run_jobs


async def test_the_worker_does_the_checks_first_then_the_samples_and_rests_when_idle() -> None:
    calls: list[str] = []
    stop = asyncio.Event()
    checks = iter(["checked", None, None])
    samples = iter(["sampled", None])

    async def check() -> str | None:
        calls.append("check")
        return next(checks, None)

    async def sample() -> str | None:
        calls.append("sample")
        found = next(samples, None)
        if found is None:
            stop.set()
        return found

    await run_jobs((check, sample), stop=stop, idle_s=0.01)

    assert calls == ["check", "check", "sample", "check", "sample"]


async def test_an_error_of_a_job_is_logged_by_its_type_and_the_worker_rests() -> None:
    stop = asyncio.Event()
    logged: list[tuple[str, dict[str, str | int]]] = []

    async def broken() -> None:
        stop.set()
        raise RuntimeError("words of the database")

    def log(event: str, /, **fields: str | int) -> None:
        logged.append((event, fields))

    await run_jobs((broken,), stop=stop, idle_s=0.01, log=log)

    assert logged == [("worker_error", {"error": "RuntimeError"})]
