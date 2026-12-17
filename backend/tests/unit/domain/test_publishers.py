# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which registered publisher a page belongs to (ADR-0034 point 6). Fictional publishers."""

import pytest

from paroles.domain.enums import PublisherKind, TrustTier
from paroles.domain.errors import InvariantViolationError
from paroles.domain.publishers import RegisteredPublishers
from paroles.domain.registry import RegistryPublisher

MEDIA = RegistryPublisher(
    domain="journal-fictif.example",
    name="Journal fictif",
    kind=PublisherKind.MEDIA,
    trust_tier=TrustTier.IDENTIFIED_MEDIA,
    hosts=("videos.journal-fictif.example", "jf-archives.example"),
)
OFFICIAL = RegistryPublisher(
    domain="ministere-fictif.example",
    name="Ministère fictif",
    kind=PublisherKind.OFFICIAL,
    trust_tier=TrustTier.OFFICIAL,
)
REGISTERED = RegisteredPublishers((MEDIA, OFFICIAL))


@pytest.mark.parametrize(
    ("url", "publisher", "trust_tier"),
    [
        ("https://journal-fictif.example/a/1", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://www.journal-fictif.example/a/1", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://JOURNAL-Fictif.Example./a/1", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://journal-fictif.example:8443/a", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        # A host the publisher lists, under its domain or not.
        ("https://videos.journal-fictif.example/v/2", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://www.videos.journal-fictif.example/v/2", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://jf-archives.example/1999/3", MEDIA, TrustTier.IDENTIFIED_MEDIA),
        ("https://www.ministere-fictif.example/discours", OFFICIAL, TrustTier.OFFICIAL),
        # Plain http: anyone on the way may have rewritten it. The publisher, no trust.
        ("http://journal-fictif.example/a/1", MEDIA, TrustTier.UNVERIFIED),
        ("http://www.ministere-fictif.example/discours", OFFICIAL, TrustTier.UNVERIFIED),
        # A subdomain it does not list may be its readers' (blogs, forums): another site.
        ("https://blogs.journal-fictif.example/a/1", None, None),
        ("https://www.blogs.journal-fictif.example/a/1", None, None),
        ("https://www.www.journal-fictif.example/a/1", None, None),
        # Look-alikes.
        ("https://evil-journal-fictif.example/a/1", None, None),
        ("https://journal-fictif.example.evil.example/a/1", None, None),
        ("https://journal-fictifexample/a/1", None, None),
        ("https://journal-fictif.example@evil.example/a/1", None, None),
        ("https://evil.example/journal-fictif.example", None, None),
        ("https://archives.example/1999/3", None, None),
        # Not a web page.
        ("ftp://journal-fictif.example/a/1", None, None),
        ("journal-fictif.example/a/1", None, None),
        ("https:///a/1", None, None),
    ],
)
def test_a_page_belongs_to_its_exact_registered_host(
    url: str, publisher: RegistryPublisher | None, trust_tier: TrustTier | None
) -> None:
    match = REGISTERED.for_url(url)

    if publisher is None:
        assert match is None
    else:
        assert match is not None
        assert (match.publisher, match.trust_tier) == (publisher, trust_tier)
        assert match.over_https is url.startswith("https://")


def test_two_publishers_never_claim_one_host() -> None:
    other = RegistryPublisher(
        domain="autre-fictif.example",
        name="Autre fictif",
        kind=PublisherKind.MEDIA,
        trust_tier=TrustTier.UNVERIFIED,
        hosts=("videos.journal-fictif.example",),
    )

    with pytest.raises(InvariantViolationError, match=r"videos\.journal-fictif\.example"):
        RegisteredPublishers((MEDIA, other))
