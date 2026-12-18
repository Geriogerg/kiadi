# SPDX-License-Identifier: AGPL-3.0-or-later
"""The content type the worker keeps with the copy of a page a contribution is held on
(roadmap S21, ADR-0034 point 8): the header as received, which names the charset, so that a
moderator's tool (S25) decodes the copy as the worker did."""

from datetime import UTC, datetime

import pytest

from paroles.application.verify_contributions import declared_type
from paroles.ports.fetch import FetchedPage

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def page(header: str | None) -> FetchedPage:
    return FetchedPage(
        final_url="https://journal-fictif.example/a",
        status=200,
        content_type="text/html",
        text="",
        body=b"",
        fetched_at=NOW,
        content_type_header=header,
    )


@pytest.mark.parametrize(
    ("header", "kept"),
    [
        ("text/html; charset=ISO-8859-1", "text/html; charset=ISO-8859-1"),
        (" text/html; charset=UTF-8 ", "text/html; charset=UTF-8"),
        # No header a copy can keep: its media type (a copy without a charset is read as UTF-8).
        (None, "text/html"),
        ("   ", "text/html"),
        ("text/html; charset=" + "x" * 300, "text/html"),
    ],
)
def test_a_copy_keeps_the_content_type_as_received_or_its_media_type(
    header: str | None, kept: str
) -> None:
    assert declared_type(page(header)) == kept
