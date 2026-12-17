# SPDX-License-Identifier: AGPL-3.0-or-later
"""X's addresses are never read as pages (roadmap S21, ADR-0030, ADR-0034 point 13)."""

import pytest

from paroles.domain.x_addresses import is_x_host, tweet_status_id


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


TWEET = "1890000000000000001"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (f"https://x.com/compte_fictif/status/{TWEET}", TWEET),
        (f"https://twitter.com/compte_fictif/status/{TWEET}", TWEET),
        (f"https://mobile.twitter.com/Compte_Fictif/status/{TWEET}/", TWEET),
        (f"https://www.x.com/compte_fictif/statuses/{TWEET}", TWEET),
        (f"http://x.com/compte_fictif/status/{TWEET}?s=20&t=abc", TWEET),
        (f"https://x.com/i/web/status/{TWEET}", TWEET),
        (f"https://X.COM./compte_fictif/status/{TWEET}#reply", TWEET),
        (f"https://x.com/compte_fictif/status/{TWEET}/photo/1", TWEET),
        (f"https://x.com/compte_fictif/status/{TWEET}/video/2", TWEET),
        # Other pages of X: never a tweet.
        ("https://x.com/compte_fictif", None),
        ("https://x.com/compte_fictif/status/", None),
        ("https://x.com/compte_fictif/status/12ab", None),
        (f"https://x.com/compte_fictif/status/{TWEET}/likes", None),
        (f"https://x.com/compte_fictif/status/{TWEET}0", None),  # 20 digits: no tweet
        (f"https://x.com/un_compte_bien_trop_long/status/{TWEET}", None),
        ("https://t.co/AbCdEf1234", None),
        (f"https://publish.twitter.com/oembed?url=https://x.com/c/status/{TWEET}", None),
        ("https://x.com/search?q=budget", None),
        (f"ftp://x.com/compte_fictif/status/{TWEET}", None),
        # Another site's address of the same shape.
        (f"https://journal-fictif.example/compte_fictif/status/{TWEET}", None),
        (f"https://x.com.evil.example/compte_fictif/status/{TWEET}", None),
        (f"https://web.archive.org/web/2026/https://x.com/compte_fictif/status/{TWEET}", None),
    ],
)
def test_the_address_of_a_tweet_names_its_id(url: str, expected: str | None) -> None:
    assert tweet_status_id(url) == expected
