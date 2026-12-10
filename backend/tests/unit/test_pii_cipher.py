# SPDX-License-Identifier: AGPL-3.0-or-later
"""E-mail addresses are encrypted at rest (roadmap S15). Keys generated here, fictional address."""

import pytest
from cryptography.fernet import Fernet

from paroles.adapters.crypto import FernetCipher, settings_cipher
from paroles.domain.errors import ConfigurationError, PiiCipherError
from paroles.settings import Settings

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


# S16-H1: changing the key must not lose the addresses already stored.
def test_an_address_encrypted_under_an_old_key_is_still_read() -> None:
    old, current = new_key(), new_key()
    stored = FernetCipher(old).encrypt(EMAIL)
    cipher = FernetCipher(current, old_keys=[old])

    assert cipher.decrypt(stored) == EMAIL
    # What is stored from now on is read with the current key alone.
    assert FernetCipher(current).decrypt(cipher.encrypt(EMAIL)) == EMAIL


def test_a_value_under_an_old_key_is_rewritten_under_the_current_one() -> None:
    old, current = new_key(), new_key()
    stored = FernetCipher(old).encrypt(EMAIL)
    cipher = FernetCipher(current, old_keys=[old])

    rewritten = cipher.rotated(stored)

    assert rewritten is not None
    assert FernetCipher(current).decrypt(rewritten) == EMAIL
    with pytest.raises(PiiCipherError):
        FernetCipher(old).decrypt(rewritten)
    # A value already under the current key is left as it is.
    assert cipher.rotated(rewritten) is None
    with pytest.raises(PiiCipherError):
        FernetCipher(new_key(), old_keys=[new_key()]).rotated(stored)


def test_an_old_key_that_is_not_a_fernet_key_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError) as error:
        FernetCipher(new_key(), old_keys=["not-an-old-fernet-key"])

    assert "PAROLES_PII_OLD_KEYS" in str(error.value)
    assert "not-an-old-fernet-key" not in str(error.value)


def test_the_cipher_of_the_settings_reads_with_the_old_keys_too() -> None:
    old, current = new_key(), new_key()
    database = "postgresql+psycopg://user:unused@localhost:1/unused"
    stored = FernetCipher(old).encrypt(EMAIL)

    without = settings_cipher(Settings(_env_file=None, database_url=database))
    rotating = settings_cipher(
        Settings(_env_file=None, database_url=database, pii_key=current, pii_old_keys=[old])
    )

    assert without is None
    assert rotating is not None
    assert rotating.decrypt(stored) == EMAIL
    hidden = Settings(_env_file=None, database_url=database, pii_key=current, pii_old_keys=[old])
    assert old not in repr(hidden)
    assert old not in hidden.model_dump_json()
