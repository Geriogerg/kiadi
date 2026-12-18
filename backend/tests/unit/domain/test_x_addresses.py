# SPDX-License-Identifier: AGPL-3.0-or-later
"""X's addresses are never read as pages (roadmap S21, ADR-0030, ADR-0034 point 13)."""

from datetime import UTC, datetime

import pytest

from paroles.domain.x_addresses import (
    TweetAddress,
    is_x_copy,
    is_x_host,
    parse_tweet,
    tweet_address,
    tweet_instant,
    tweet_status_id,
)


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
        # A leading zero would give one tweet two ids (review of part e): X writes none.
        (f"https://x.com/compte_fictif/status/0{TWEET[:18]}", None),
        ("https://x.com/compte_fictif/status/0", None),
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


# S21-E1 (ADR-0034 point 14): the address of a tweet names its id, and the handle typed in it
# (an address of X answers whatever handle it holds: it is never the author's).
@pytest.mark.parametrize(
    ("url", "handle"),
    [
        (f"https://x.com/compte_fictif/status/{TWEET}", "compte_fictif"),
        (f"https://www.twitter.com/Compte_Fictif/statuses/{TWEET}?s=20", "Compte_Fictif"),
        (f"https://mobile.x.com/compte_fictif/status/{TWEET}/photo/1", "compte_fictif"),
        (f"https://x.com/i/web/status/{TWEET}", None),
    ],
)
def test_a_tweet_address_is_recognized(url: str, handle: str | None) -> None:
    assert parse_tweet(url) == TweetAddress(status_id=TWEET, handle=handle)


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/compte_fictif",
        "https://x.com/search?q=budget",
        "https://x.com/i/lists/1890000000000000001",
        "https://t.co/AbCdEf1234",
        f"https://x.com.evil.example/compte_fictif/status/{TWEET}",
        f"https://xx.com/compte_fictif/status/{TWEET}",
        f"https://twitter.co/compte_fictif/status/{TWEET}",
        f"https://nitter.net/compte_fictif/status/{TWEET}",
    ],
)
def test_other_x_addresses_are_not_tweets(url: str) -> None:
    assert parse_tweet(url) is None
    assert tweet_status_id(url) is None


# S21-E1 (ADR-0034 point 14): a tweet's id holds the instant it was posted (a "snowflake": the
# milliseconds since 2010-11-04T01:42:54.657Z, shifted 22 bits); an id counted one by one, from
# before snowflakes, holds none.
def test_the_instant_of_a_tweet_comes_from_its_id() -> None:
    posted = datetime(2026, 12, 17, 9, 30, 15, 123_000, tzinfo=UTC)
    milliseconds = int(posted.timestamp() * 1000) - 1_288_834_974_657
    status_id = str((milliseconds << 22) | 0b1011)  # the low bits: a machine and a sequence

    assert tweet_instant(status_id) == posted
    # The first tweets, counted one by one (invented ids, below and at the boundary).
    assert tweet_instant("7") is None
    assert tweet_instant("29999999999") is None


def test_the_address_kept_for_a_tweet_names_its_author_once_known() -> None:
    assert tweet_address(TWEET) == f"https://x.com/i/web/status/{TWEET}"
    assert tweet_address(TWEET, author="Compte_Fictif") == (
        f"https://x.com/Compte_Fictif/status/{TWEET}"
    )


# S21-E2 (ADR-0034 point 13): the known copies of X (an archive of an address of X, the
# front-ends that show its pages) are X too: never read as pages; only x.com's address is taken.
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (f"https://web.archive.org/web/20261217000000/https://x.com/c/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026*/twitter.com/c/status/{TWEET}", True),
        (f"http://archive.ph/20261217/https://mobile.twitter.com/c/status/{TWEET}", True),
        (f"https://nitter.net/compte_fictif/status/{TWEET}", True),
        (f"https://nitter.poast.org/compte_fictif/status/{TWEET}#m", True),
        (f"https://xcancel.com/compte_fictif/status/{TWEET}", True),
        (f"https://fxtwitter.com/compte_fictif/status/{TWEET}", True),
        (f"https://d.fxtwitter.com/compte_fictif/status/{TWEET}", True),
        (f"https://vxtwitter.com/compte_fictif/status/{TWEET}", True),
        (f"https://fixupx.com/compte_fictif/status/{TWEET}", True),
        # An archive of a front-end, an archived address written percent-encoded (review of
        # part e: these passed as ordinary pages).
        (f"https://web.archive.org/web/2026/https://nitter.net/c/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/https://fxtwitter.com/c/status/{TWEET}", True),
        (f"https://archive.ph/2026/https://xcancel.com/c/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/https%3A%2F%2Fx.com%2Fc%2Fstatus%2F{TWEET}", True),
        (f"https://web.archive.org/web/2026/https:%2F%2Fx.com/c/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/x%2Ecom/c/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/https://twitter.com%2Fc/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/https%253A%252F%252Fx.com%252Fc/status/{TWEET}", True),
        (f"https://web.archive.org/web/2026/https://user@x.com/c/status/{TWEET}", True),
        # An archive of another site, a site that names X in its path: not a copy of X.
        ("https://web.archive.org/web/2026/https://www.journal-fictif.fr/x.com-article", False),
        ("https://web.archive.org/web/2026/https%3A%2F%2Fwww.journal-fictif.fr%2Fx.com-a", False),
        ("https://www.journal-fictif.fr/politique/x.com/twitter.com", False),
        ("https://notnitter.net/compte_fictif", False),
        (f"https://x.com/compte_fictif/status/{TWEET}", False),  # X itself, not a copy
    ],
)
def test_the_known_copies_of_x_are_recognized(url: str, expected: object) -> None:
    assert is_x_copy(url) is expected
