# SPDX-License-Identifier: AGPL-3.0-or-later
"""The source of a held contribution, read again from its kept copy (roadmap S25, ADR-0036).

Implements ``ports.snapshots.KeptCopies`` on a ``SnapshotStore``: a page is decoded again with
the Content-Type header it was received with, as the fetcher decoded it; an answer of oEmbed is
read again as the reader of tweets read it. Nothing is fetched.
"""

from paroles.adapters.web.fetch import Answer, decode_body
from paroles.adapters.web.x_oembed import tweet_of_answer
from paroles.domain.errors import CopyMissingError
from paroles.domain.verification_queue import ContributionEvidence
from paroles.ports.fetch import FetchedPage, FetchFailure
from paroles.ports.snapshots import SnapshotStore
from paroles.ports.tweets import Tweet, TweetUnavailable

# A page kept before its Content-Type was recorded (migration 0036) was a page of HTML.
_PAGE_TYPE = "text/html"
# A kept answer of oEmbed is JSON (ADR-0034 point 8), recorded or not.
_OEMBED_TYPE = "application/json"
_OK = 200


class SnapshotCopies:
    def __init__(self, store: SnapshotStore) -> None:
        self._store = store

    def page(self, evidence: ContributionEvidence) -> FetchedPage:
        body = self._store.read(evidence.storage_key, sha256=evidence.sha256)
        header = evidence.content_type
        media_type = (header or _PAGE_TYPE).split(";", 1)[0].strip().lower()
        return FetchedPage(
            final_url=evidence.final_url,
            status=_OK,
            content_type=media_type,
            text=decode_body(body, header),
            body=body,
            fetched_at=evidence.captured_at,
            content_type_header=header,
        )

    def tweet(self, evidence: ContributionEvidence, *, status_id: str) -> Tweet | TweetUnavailable:
        body = self._store.read(evidence.storage_key, sha256=evidence.sha256)
        answer = Answer(
            status=_OK,
            content_type_header=evidence.content_type or _OEMBED_TYPE,
            body=body,
            received_at=evidence.captured_at,
        )
        read = tweet_of_answer(status_id, answer)
        if isinstance(read, FetchFailure):
            raise CopyMissingError("the kept copy is no answer of oEmbed")
        return read
