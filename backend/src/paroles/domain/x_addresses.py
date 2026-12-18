# SPDX-License-Identifier: AGPL-3.0-or-later
"""The addresses of X, formerly Twitter (roadmap S21, ADR-0030, ADR-0034 points 13 and 14). Pure.

X is never scraped: a page of x.com, twitter.com or t.co is never read as a page, at the
address a contributor gives nor at any redirection, and neither is a known copy of one (an
archive of an address of X, a front-end that shows its pages); a tweet is read only through
oEmbed.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote, urlsplit

X_DOMAINS = ("x.com", "twitter.com", "t.co")
# The hosts a tweet is shown at (t.co only shortens links: it names no tweet).
_TWEET_HOSTS = frozenset(
    f"{prefix}{domain}" for prefix in ("", "www.", "mobile.") for domain in ("x.com", "twitter.com")
)
# A handle, by X's rules: 1 to 15 letters, digits or underscores, written without its @.
X_HANDLE_PATTERN = r"[A-Za-z0-9_]{1,15}"
X_HANDLE = re.compile(X_HANDLE_PATTERN)
# /<account>/status/<id>, or /i/web/status/<id>; a photo or a video of the tweet is the tweet.
# An id is written without a leading zero: one tweet, one id (the source's external id).
_TWEET_PATH = re.compile(
    rf"/(?:(?P<handle>{X_HANDLE_PATTERN})|i/web)/status(?:es)?/(?P<id>[1-9][0-9]{{0,18}})"
    r"(?:/(?:photo|video)/[0-9]+)?/?"
)
# The sites that show the pages of X under their own name (front-ends in the manner of Nitter,
# and the services that rewrite a tweet's link for a preview), and their subdomains. A short
# list of the best known, as of December 2026: another one is read as any site, and its
# redirection to X is refused (ADR-0034 point 13).
X_FRONT_ENDS = (
    "nitter.net",
    "nitter.poast.org",
    "nitter.privacydev.net",
    "xcancel.com",
    "fxtwitter.com",
    "vxtwitter.com",
    "fixupx.com",
    "fixvx.com",
)
# The archives whose long addresses name the archived address in their path.
X_ARCHIVES = ("web.archive.org", "archive.ph", "archive.today", "archive.is")
# In the path of an archive, once percent-decoded: the archived address, its scheme and its
# user optional, on a host of X or of a front-end of X.
_ARCHIVED_X = re.compile(
    r"/(?:https?:/{1,2})?(?:[^/@?#]*@)?(?:[a-z0-9-]+\.)*"
    rf"(?:{'|'.join(re.escape(domain) for domain in (*X_DOMAINS, *X_FRONT_ENDS))})"
    r"\.?(?::[0-9]+)?(?:[/?#]|$)",
    re.IGNORECASE,
)
# Twitter's snowflake ids: the milliseconds since this instant, shifted 22 bits. The ids counted
# one by one before them (until November 2010) stay below this one, which as a snowflake would be
# within the first seconds after its start: such an id tells no instant.
_SNOWFLAKE_EPOCH = datetime(2010, 11, 4, 1, 42, 54, 657_000, tzinfo=UTC)
_FIRST_SNOWFLAKE = 30_000_000_000
_TIME_SHIFT = 22


@dataclass(frozen=True, slots=True)
class TweetAddress:
    """What the address of a tweet says: its id, and the handle written in it (None for
    ``/i/web/status/<id>``). X shows a tweet at any handle: the one written is never its
    author's."""

    status_id: str
    handle: str | None


def _under(name: str, domains: tuple[str, ...]) -> bool:
    return any(name == domain or name.endswith(f".{domain}") for domain in domains)


def is_x_host(host: str) -> bool:
    """Whether ``host`` is one of X's domains or a name under one (case and the root's final dot
    ignored); a look-alike such as ``notx.com`` or ``x.com.evil.example`` is another site."""
    return _under(host.lower().removesuffix("."), X_DOMAINS)


def is_x_copy(url: str) -> bool:
    """Whether ``url`` shows a page of X on another site: a front-end of ``X_FRONT_ENDS``, or an
    archive of ``X_ARCHIVES`` whose address names an address of X or of such a front-end, even
    percent-encoded."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if host is None:
        return False
    name = host.removesuffix(".")
    if _under(name, X_FRONT_ENDS):
        return True
    if not _under(name, X_ARCHIVES):
        return False
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    # An archive answers an archived address written percent-encoded, even more than once.
    while (decoded := unquote(path)) != path:
        path = decoded
    return _ARCHIVED_X.search(path) is not None


def parse_tweet(url: str) -> TweetAddress | None:
    """The tweet ``url`` shows; None for any other address, of X or not (an account, a search,
    a shortened link, a copy on another site)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or host is None:
        return None
    if host.removesuffix(".") not in _TWEET_HOSTS:
        return None
    found = _TWEET_PATH.fullmatch(parts.path)
    if found is None:
        return None
    return TweetAddress(status_id=found.group("id"), handle=found.group("handle"))


def tweet_status_id(url: str) -> str | None:
    """The id of the tweet ``url`` shows; None for any other address."""
    tweet = parse_tweet(url)
    return None if tweet is None else tweet.status_id


def tweet_instant(status_id: str) -> datetime | None:
    """The instant a tweet was posted, from its id (UTC, to the millisecond); None for an id
    from before snowflakes."""
    number = int(status_id)
    if number < _FIRST_SNOWFLAKE:
        return None
    return _SNOWFLAKE_EPOCH + timedelta(milliseconds=number >> _TIME_SHIFT)


def tweet_address(status_id: str, *, author: str | None = None) -> str:
    """The address a tweet is kept at: ``https://x.com/<author>/status/<id>`` once its author is
    known (from X, never from the address sent), ``https://x.com/i/web/status/<id>`` before."""
    if author is None:
        return f"https://x.com/i/web/status/{status_id}"
    return f"https://x.com/{author}/status/{status_id}"
