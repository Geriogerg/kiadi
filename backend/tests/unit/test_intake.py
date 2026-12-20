# SPDX-License-Identifier: AGPL-3.0-or-later
"""The limit each form puts on one client (reports, replies, feedback): how long it waits."""

from datetime import UTC, datetime, timedelta

import pytest

from paroles.application.intake import ClientLimit
from paroles.domain.errors import RateLimitedError

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def wait(limit: ClientLimit, oldest: datetime) -> int:
    with pytest.raises(RateLimitedError) as refused:
        limit.check(2, oldest, now=NOW)
    return refused.value.retry_after_s


def test_a_client_waits_until_the_oldest_of_the_window_leaves_it() -> None:
    limit = ClientLimit(2, 3600)

    limit.check(1, NOW, now=NOW)  # under the limit: nothing refused
    assert wait(limit, NOW - timedelta(minutes=50)) == 600


def test_the_wait_never_exceeds_the_window_when_the_database_clock_is_ahead() -> None:
    # The rows are stamped by the database's clock, the limit reads the application's.
    assert wait(ClientLimit(2, 3600), NOW + timedelta(seconds=1)) == 3600
