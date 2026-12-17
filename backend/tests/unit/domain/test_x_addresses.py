# SPDX-License-Identifier: AGPL-3.0-or-later
"""X's addresses are never read as pages (roadmap S21, ADR-0030, ADR-0034 point 13)."""

import pytest

from paroles.domain.x_addresses import is_x_host


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("x.com", True),
        ("X.COM", True),
        ("x.com.", True),  # the root's final dot
        ("www.x.com", True),
        ("twitter.com", True),
        ("mobile.twitter.com", True),
        ("publish.twitter.com", True),
        ("t.co", True),
        ("pbs.t.co", True),
        # Look-alikes are other sites.
        ("notx.com", False),
        ("xx.com", False),
        ("x.co", False),
        ("x.com.evil.example", False),
        ("twitter.com.example.org", False),
        ("nottwitter.com", False),
        ("t.com", False),
        ("t.co.uk", False),
        ("x", False),
        ("com", False),
        ("", False),
    ],
)
def test_x_hosts_are_recognized_and_look_alikes_are_not(host: str, expected: object) -> None:
    assert is_x_host(host) is expected
