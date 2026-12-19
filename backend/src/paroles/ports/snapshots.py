# SPDX-License-Identifier: AGPL-3.0-or-later
"""The private copies of the pages contributions were checked on (roadmap S21, ADR-0034
point 9).

The body a fetch received is compressed and set aside (``staging/``) while its contribution is
checked; the decision keeps it (``kept/<sha256>.gz``) when the contribution is published or
held for review, and the copy set aside is removed once the decision is committed, or when the
work is thrown away. The copies are never served.
"""

from dataclasses import dataclass
from typing import Protocol

from paroles.domain.verification_queue import ContributionEvidence
from paroles.ports.fetch import FetchedPage
from paroles.ports.tweets import Tweet, TweetUnavailable


@dataclass(frozen=True, slots=True)
class StagedCopy:
    """A body set aside until its decision: where it waits, and the SHA-256 of the bytes
    received (once their content encoding is undone), which names the kept copy."""

    storage_key: str
    sha256: str


class SnapshotStore(Protocol):
    def stage(self, body: bytes, *, name: str) -> StagedCopy:
        """Compress ``body`` and set it aside under ``name`` (one per attempt of a
        contribution's checks)."""
        ...

    def keep(self, staged: StagedCopy) -> str:
        """Keep the copy for good, once per content (idempotent); its storage key."""
        ...

    def discard(self, staged: StagedCopy) -> None:
        """Remove the copy set aside; nothing happens if it is gone already."""
        ...

    def read(self, storage_key: str, *, sha256: str) -> bytes:
        """The body of a kept copy as it was received, for a moderator to decide on (S25).

        Raises:
            CopyMissingError: If it is gone, or does not hold what ``sha256`` names.
        """
        ...


class KeptCopies(Protocol):
    """The source of a held contribution, read again from its kept copy as the checks read it
    (S25): a moderator decides on that, never on the page as it is today."""

    def page(self, evidence: ContributionEvidence) -> FetchedPage:
        """The page as it was received, decoded again as it was then.

        Raises:
            CopyMissingError: If the copy is gone, or is not the one ``evidence`` names.
        """
        ...

    def tweet(self, evidence: ContributionEvidence, *, status_id: str) -> Tweet | TweetUnavailable:
        """The tweet ``status_id`` as the kept answer of oEmbed shows it.

        Raises:
            CopyMissingError: If the copy is gone, is not the one ``evidence`` names, or is no
                answer of oEmbed.
        """
        ...
