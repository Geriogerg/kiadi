# SPDX-License-Identifier: AGPL-3.0-or-later
"""The test database server itself: what the integration tests need of it."""

import pytest
from testcontainers.community.postgres import PostgresContainer

pytestmark = pytest.mark.integration

MIB = 1024 * 1024


def test_the_test_server_has_room_for_parallel_queries(postgres_server: PostgresContainer) -> None:
    # A parallel query asks Postgres for shared memory in segments of 32 MiB. Docker's default for
    # a container is 64 MiB on a CI machine (6 GiB under OrbStack): a busy CI run ran out of it
    # ("could not resize shared memory segment", 2026-12-19). The tests set it themselves.
    config = postgres_server.get_wrapped_container().attrs["HostConfig"]

    assert config["ShmSize"] == 256 * MIB


def test_docker_has_five_minutes_to_answer_for_the_test_server(
    postgres_server: PostgresContainer,
) -> None:
    # Removing the server after the last test took a busy CI machine more than the client's default
    # of 60 seconds, twice: every test had passed, and the run failed (2026-12-24 and 2026-12-25).
    assert postgres_server.get_docker_client().client.api.timeout == 300
