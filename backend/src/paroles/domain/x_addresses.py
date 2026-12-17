# SPDX-License-Identifier: AGPL-3.0-or-later
"""The addresses of X, formerly Twitter (roadmap S21, ADR-0030, ADR-0034 point 13). Pure.

X is never scraped: a page of x.com, twitter.com or t.co is never read as a page, at the
address a contributor gives nor at any redirection; a tweet is read only through oEmbed.
"""

X_DOMAINS = ("x.com", "twitter.com", "t.co")


def is_x_host(host: str) -> bool:
    """Whether ``host`` is one of X's domains or a name under one (case and the root's final dot
    ignored); a look-alike such as ``notx.com`` or ``x.com.evil.example`` is another site."""
    name = host.lower().removesuffix(".")
    return any(name == domain or name.endswith(f".{domain}") for domain in X_DOMAINS)
