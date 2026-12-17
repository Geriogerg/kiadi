# SPDX-License-Identifier: AGPL-3.0-or-later
"""The addresses of X, formerly Twitter (roadmap S21, ADR-0030, ADR-0034 point 13). Pure.

X is never scraped: a page of x.com, twitter.com or t.co is never read as a page, at the
address a contributor gives nor at any redirection; a tweet is read only through oEmbed.
"""

import re
from urllib.parse import urlsplit

X_DOMAINS = ("x.com", "twitter.com", "t.co")
# The hosts a tweet is shown at (t.co only shortens links: it names no tweet).
_TWEET_HOSTS = frozenset(
    f"{prefix}{domain}" for prefix in ("", "www.", "mobile.") for domain in ("x.com", "twitter.com")
)
# /<account>/status/<id>, or /i/web/status/<id>; a photo or a video of the tweet is the tweet.
_TWEET_PATH = re.compile(
    r"/(?:[A-Za-z0-9_]{1,15}|i/web)/status(?:es)?/([0-9]{1,19})(?:/(?:photo|video)/[0-9]+)?/?"
)


def is_x_host(host: str) -> bool:
    """Whether ``host`` is one of X's domains or a name under one (case and the root's final dot
    ignored); a look-alike such as ``notx.com`` or ``x.com.evil.example`` is another site."""
    name = host.lower().removesuffix(".")
    return any(name == domain or name.endswith(f".{domain}") for domain in X_DOMAINS)


def tweet_status_id(url: str) -> str | None:
    """The id of the tweet ``url`` shows; None for any other address, of X or not (an account,
    a search, a shortened link, a copy on another site)."""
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
    return None if found is None else found.group(1)
