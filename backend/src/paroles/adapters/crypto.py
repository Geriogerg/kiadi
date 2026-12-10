# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fernet encryption of personal data at rest (roadmap S15).

Fernet (the ``cryptography`` package) is AES-128-CBC with an HMAC-SHA256: a stored value cannot
be read nor altered without the key. The standard library has no authenticated encryption.

The key can be changed without losing what is stored (roadmap S16): the former keys still
read, the current one alone writes, and ``paroles ops rotate-pii-key`` rewrites what the
former keys wrote. After it, they can be forgotten.
"""

from collections.abc import Sequence

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from paroles.domain.errors import ConfigurationError, PiiCipherError
from paroles.settings import Settings

_GENERATE = (
    'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
)


def _fernet(key: str, setting: str) -> Fernet:
    """
    Raises:
        ConfigurationError: If ``key`` is not a Fernet key. The message never holds it.
    """
    try:
        return Fernet(key.encode("ascii"))
    except ValueError:  # also UnicodeEncodeError: neither says more than the key is wrong
        raise ConfigurationError(
            f"{setting} is not a Fernet key (32 bytes, URL-safe base64). Generate one "
            f"with: {_GENERATE}"
        ) from None


class FernetCipher:
    """``PiiCipher`` under the current Fernet key (``PAROLES_PII_KEY``), which writes, and the
    former ones (``PAROLES_PII_OLD_KEYS``), which only read."""

    def __init__(self, key: str, *, old_keys: Sequence[str] = ()) -> None:
        """
        Raises:
            ConfigurationError: If a key is not a Fernet key. The message never holds it.
        """
        self._current = _fernet(key, "PAROLES_PII_KEY")
        former = [_fernet(old, "A key of PAROLES_PII_OLD_KEYS") for old in old_keys]
        self._any = MultiFernet([self._current, *former])

    def encrypt(self, value: str) -> bytes:
        return self._current.encrypt(value.encode("utf-8"))

    def decrypt(self, stored: bytes) -> str:
        try:
            return self._any.decrypt(stored).decode("utf-8")
        except InvalidToken:
            raise PiiCipherError(
                "a stored value cannot be read with the keys of this server"
            ) from None

    def rotated(self, stored: bytes) -> bytes | None:
        try:
            self._current.decrypt(stored)
        except InvalidToken:
            return self.encrypt(self.decrypt(stored))
        return None


def settings_cipher(settings: Settings) -> FernetCipher | None:
    """The cipher of the settings; None without ``PAROLES_PII_KEY``.

    Raises:
        ConfigurationError: If a key is not a Fernet key.
    """
    if settings.pii_key is None:
        return None
    return FernetCipher(
        settings.pii_key.get_secret_value(),
        old_keys=[old.get_secret_value() for old in settings.pii_old_keys],
    )
