# SPDX-License-Identifier: AGPL-3.0-or-later
"""The source of a held contribution, read again from its kept copy (roadmap S25, ADR-0036): a
moderator decides on what the checks read, never on the page as it is today.

A fictional page and a fictional answer of oEmbed (invented handle, words and id).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.unit.test_x_oembed import TWEET, TWEET_HTML, answer

from paroles.adapters.kept_copies import SnapshotCopies
from paroles.adapters.snapshot_files import FileSnapshotStore
from paroles.domain.errors import CopyMissingError
from paroles.domain.ids import ContributionId, uuid7
from paroles.domain.verification_queue import ContributionEvidence
from paroles.ports.fetch import FetchedPage
from paroles.ports.tweets import Tweet, TweetUnavailable

CAPTURED = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)
URL = "https://www.journal-fictif.example/politique/lycees"
PAGE = "<html><body><p>« Nous rénoverons le lycée de la vallée. »</p></body></html>"


def kept(store: FileSnapshotStore, body: bytes, content_type: str | None) -> ContributionEvidence:
    staged = store.stage(body, name="c-1")
    return ContributionEvidence(
        contribution_id=ContributionId(uuid7()),
        storage_key=store.keep(staged),
        sha256=staged.sha256,
        final_url=URL,
        captured_at=CAPTURED,
        content_type=content_type,
    )


# S25-a20
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (PAGE.encode("iso-8859-1"), "text/html; charset=ISO-8859-1"),  # the header's charset
        (
            PAGE.replace("<html>", '<html><meta charset="windows-1252">').encode("cp1252"),
            "text/html",  # the page's own <meta>
        ),
        (PAGE.encode(), None),  # a copy kept before its content type was (migration 0036)
    ],
)
def test_a_kept_page_is_read_again_as_the_fetcher_decoded_it(
    tmp_path: Path, body: bytes, content_type: str | None
) -> None:
    store = FileSnapshotStore(tmp_path)
    evidence = kept(store, body, content_type)

    page = SnapshotCopies(store).page(evidence)

    assert page == FetchedPage(
        final_url=URL,
        status=200,
        content_type="text/html",
        text=body.decode(
            {"text/html; charset=ISO-8859-1": "latin-1", "text/html": "cp1252"}.get(
                content_type or "", "utf-8"
            )
        ),
        body=body,
        fetched_at=CAPTURED,
        content_type_header=content_type,
    )
    assert "rénoverons" in page.text


# S25-a21
def test_a_kept_answer_of_oembed_is_read_again_as_the_tweet_it_was(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    body = json.dumps(answer()).encode()
    evidence = kept(store, body, "application/json")

    tweet = SnapshotCopies(store).tweet(evidence, status_id=TWEET)

    assert isinstance(tweet, Tweet)
    assert (tweet.status_id, tweet.author, tweet.html) == (TWEET, "compte_fictif", TWEET_HTML)
    assert (tweet.answer, tweet.read_at, tweet.is_retweet) == (body, CAPTURED, False)


def test_a_kept_answer_without_the_embed_of_a_tweet_is_still_none(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    body = json.dumps(answer(html=None)).encode()

    read = SnapshotCopies(store).tweet(kept(store, body, None), status_id=TWEET)

    assert read == TweetUnavailable("no_embed", answer=body, read_at=CAPTURED)


def test_a_copy_gone_or_no_answer_of_oembed_is_missing(tmp_path: Path) -> None:
    store = FileSnapshotStore(tmp_path)
    copies = SnapshotCopies(store)
    page = kept(store, PAGE.encode(), "text/html")
    (tmp_path / page.storage_key).unlink()
    not_json = kept(store, b"<html>une erreur</html>", "application/json")

    with pytest.raises(CopyMissingError):
        copies.page(page)
    with pytest.raises(CopyMissingError):
        copies.tweet(not_json, status_id=TWEET)
