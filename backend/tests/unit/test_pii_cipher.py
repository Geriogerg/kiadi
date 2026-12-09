# SPDX-License-Identifier: AGPL-3.0-or-later
"""E-mail addresses are encrypted at rest (roadmap S15). Keys generated here, fictional address."""

import pytest
from cryptography.fernet import Fernet

from paroles.adapters.crypto import FernetCipher
from paroles.domain.errors import ConfigurationError, PiiCipherError

EMAIL = "camille@example.org"


def new_key() -> str:
    return Fernet.generate_key().decode("ascii")


# S15-A4
def test_an_email_is_stored_encrypted_and_read_back() -> None:
    cipher = FernetCipher(new_key())

    stored = cipher.encrypt(EMAIL)

    assert isinstance(stored, bytes)
    assert EMAIL.encode() not in stored
    assert b"camille" not in stored
    assert b"example.org" not in stored
    assert cipher.decrypt(stored) == EMAIL
    # Two encryptions of one address differ: a stored value tells nothing about another.
    assert cipher.encrypt(EMAIL) != stored

    corrupted = stored[:-4] + b"AAAA"
    for cipher_used, value in ((FernetCipher(new_key()), stored), (cipher, corrupted)):
        with pytest.raises(PiiCipherError) as error:
            cipher_used.decrypt(value)
        # Neither the address nor the stored value is in the error, nor in what caused it.
        assert EMAIL not in str(error.value)
        assert stored.decode("ascii")[:16] not in str(error.value)
        assert error.value.__cause__ is None


def test_a_key_that_is_not_a_fernet_key_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as error:
        FernetCipher("not-a-fernet-key")

    assert "PAROLES_PII_KEY" in str(error.value)
    assert "not-a-fernet-key" not in str(error.value)
