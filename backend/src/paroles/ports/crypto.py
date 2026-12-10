# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encryption of personal data at rest (roadmap S15): the e-mail address of who sends a notice
or asks for a right of reply."""

from typing import Protocol


class PiiCipher(Protocol):
    """Authenticated encryption under the key of the server."""

    def encrypt(self, value: str) -> bytes:
        """The value as stored: unreadable without the key, different at each call."""
        ...

    def decrypt(self, stored: bytes) -> str:
        """The value read back.

        Raises:
            PiiCipherError: If the key is not the one that encrypted it, or the stored value
                was altered. The error holds neither the value nor what was stored.
        """
        ...

    def rotated(self, stored: bytes) -> bytes | None:
        """The value rewritten under the current key; None if it is under it already.

        Raises:
            PiiCipherError: If no key of the server reads it.
        """
        ...
