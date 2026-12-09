# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fernet encryption of personal data at rest (roadmap S15).

Fernet (the ``cryptography`` package) is AES-128-CBC with an HMAC-SHA256: a stored value cannot
be read nor altered without the key. The standard library has no authenticated encryption.
"""

from cryptography.fernet import Fernet, InvalidToken

from paroles.domain.errors import ConfigurationError, PiiCipherError


class FernetCipher:
    """``PiiCipher`` under one Fernet key (``PAROLES_PII_KEY``)."""

    def __init__(self, key: str) -> None:
        """
        Raises:
            ConfigurationError: If ``key`` is not a Fernet key. The message never holds it.
        """
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except ValueError:  # also UnicodeEncodeError: neither says more than the key is wrong
            raise ConfigurationError(
                "PAROLES_PII_KEY is not a Fernet key (32 bytes, URL-safe base64). Generate one "
                'with: python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"'
            ) from None

    def encrypt(self, value: str) -> bytes:
        return self._fernet.encrypt(value.encode("utf-8"))

    def decrypt(self, stored: bytes) -> str:
        try:
            return self._fernet.decrypt(stored).decode("utf-8")
        except InvalidToken:
            raise PiiCipherError(
                "a stored value cannot be read with the key of this server"
            ) from None
