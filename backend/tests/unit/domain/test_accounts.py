# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rules of a contributor's account (roadmap S19, ADR-0032)."""

import hashlib
import re
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from paroles.application.moderate_statement import (
    MODERATOR_ROLE,
    is_moderator,
    signs_as_moderation,
)
from paroles.domain.accounts import (
    ANONYMOUS_HANDLE_PREFIX,
    IMPORTER_ROLE,
    account_email,
    anonymized,
    email_lookup_hash,
    is_importer,
    lookup_form,
    new_anonymous_handle,
    new_handle,
    retired_handle_fingerprint,
)
from paroles.domain.entities import AppUser
from paroles.domain.enums import UserKind
from paroles.domain.errors import InvariantViolationError
from paroles.domain.ids import UserId, uuid7

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
KEY = "a-test-key-not-a-secret"


def test_an_account_address_is_kept_as_typed_once_trimmed() -> None:
    assert account_email("  Lectrice.Fictive@Example.ORG ") == "Lectrice.Fictive@Example.ORG"


def test_the_lookup_form_lowers_the_ascii_letters() -> None:
    assert lookup_form(" Lectrice.Fictive@Example.ORG ") == "lectrice.fictive@example.org"


@pytest.mark.parametrize(
    "address",
    [
        "x@straße.de",  # another domain than strasse.de: it must never fold into it
        chr(0x212A) + "im@example.org",  # the Kelvin sign, which casefolds to a plain "k"
        chr(0xFB01) + "le@example.org",  # the "fi" ligature
        "lectrice@exämple.org",
    ],
)
def test_an_account_address_is_plain_ascii(address: str) -> None:
    # Two different mailboxes must never share an account (ADR-0032, decision 4).
    with pytest.raises(InvariantViolationError) as refused:
        account_email(address)

    assert address not in str(refused.value)
    assert "@" not in str(refused.value)


@pytest.mark.parametrize("address", ["", "   ", "pas-une-adresse", "a@b", "a b@example.org"])
def test_an_address_that_is_not_one_is_refused(address: str) -> None:
    with pytest.raises(InvariantViolationError):
        account_email(address)


def test_the_lookup_hash_is_keyed_hex_and_never_holds_the_address() -> None:
    hashed = email_lookup_hash("Lectrice.Fictive@Example.org", key=KEY)

    assert len(hashed) == 64
    assert int(hashed, 16) >= 0
    assert "lectrice" not in hashed
    assert hashed == email_lookup_hash(" lectrice.fictive@example.ORG", key=KEY)
    assert hashed != email_lookup_hash("lectrice.fictive@example.org", key="another-key")
    assert hashed != email_lookup_hash("lecteur.fictif@example.org", key=KEY)


def test_a_new_handle_is_lowered_and_trimmed() -> None:
    assert new_handle("  Lectrice_Fictive ") == "lectrice_fictive"


@pytest.mark.parametrize(
    "handle",
    [
        "a",  # too short
        "x" * 32,  # too long
        "-lectrice",
        "lectrice fictive",
        "lectrice@fictive",
        "bot:lectrice",
        "lectrïce",
        f"{ANONYMOUS_HANDLE_PREFIX}0123456789ab",  # what a deleted account becomes
        "Deleted-User-1",
        "admin",
        "moderation",
        "paroles",
    ],
)
def test_a_new_handle_outside_the_rules_is_refused(handle: str) -> None:
    with pytest.raises(InvariantViolationError) as refused:
        new_handle(handle)

    # The message is one of two fixed sentences (a one-letter handle is found in any sentence).
    if len(handle) > 1:
        assert handle.strip().lower() not in str(refused.value)


def test_an_anonymous_handle_fits_the_handle_rule_and_is_drawn_at_random() -> None:
    drawn = {new_anonymous_handle() for _ in range(20)}

    assert len(drawn) == 20
    for handle in drawn:
        assert handle.startswith(ANONYMOUS_HANDLE_PREFIX)
        assert len(handle) == len(ANONYMOUS_HANDLE_PREFIX) + 12
        # The entity checks the handle rule (and the database repeats it).
        AppUser(id=UserId(uuid7()), kind=UserKind.HUMAN, handle=handle, created_at=NOW)


def test_anonymizing_an_account_changes_its_handle_and_hides_its_profile() -> None:
    user = AppUser(id=UserId(uuid7()), kind=UserKind.HUMAN, handle="lectrice", created_at=NOW)

    gone = anonymized(user, handle="deleted-user-0123456789ab", now=NOW)

    assert gone.id == user.id
    assert gone.handle == "deleted-user-0123456789ab"
    assert gone.public_profile is False
    assert gone.deleted_at == NOW
    assert gone.created_at == user.created_at


def test_an_anonymized_moderator_still_signs_as_the_moderation() -> None:
    # ADR-0027, decision 3: their past edits stay signed "la modération" after the deletion.
    moderator = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle="moderation-fictive",
        created_at=NOW,
        roles=(MODERATOR_ROLE,),
    )

    gone = anonymized(moderator, handle="deleted-user-0123456789ab", now=NOW)

    assert signs_as_moderation(gone)
    assert not is_moderator(gone)


def test_an_account_is_anonymized_once() -> None:
    user = AppUser(
        id=UserId(uuid7()), kind=UserKind.HUMAN, handle="lectrice", created_at=NOW, deleted_at=NOW
    )

    with pytest.raises(InvariantViolationError):
        anonymized(user, handle="deleted-user-0123456789ab", now=NOW)


# S21 (ADR-0034 point 10): the handle of a deleted account is never given again, and is kept only
# as a keyed fingerprint: the table of retired handles cannot be read back into handles.
def test_a_retired_handle_is_a_keyed_fingerprint() -> None:
    fingerprint = retired_handle_fingerprint("camille-temoin", secret="not-a-real-secret")

    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint)
    assert fingerprint == retired_handle_fingerprint(" Camille-Temoin ", secret="not-a-real-secret")
    assert fingerprint != retired_handle_fingerprint("camille-temoin", secret="another-secret")
    assert fingerprint != retired_handle_fingerprint("camille-temoins", secret="not-a-real-secret")
    assert fingerprint != hashlib.sha256(b"camille-temoin").hexdigest()
    # Its own key, drawn from the secret: never the hash an address is found by.
    assert fingerprint != email_lookup_hash("camille-temoin@example.org", key="not-a-real-secret")


def test_only_a_person_account_with_the_importer_role_imports() -> None:
    # S37 (ADR-0031, ADR-0037): an administrator gives the role to a person who contributes.
    importer = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.HUMAN,
        handle="importatrice-fictive",
        created_at=NOW,
        roles=(IMPORTER_ROLE,),
    )
    assert IMPORTER_ROLE == "importer"
    assert is_importer(importer)
    assert not is_importer(replace(importer, roles=()))
    assert not is_importer(replace(importer, roles=(MODERATOR_ROLE,)))
    assert not is_importer(replace(importer, deleted_at=NOW))
    # An administrator never contributes, nor does a bot, whatever roles they hold.
    assert not is_importer(replace(importer, kind=UserKind.ADMIN))
    bot = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.BOT,
        handle="bot:exemple",
        created_at=NOW,
        roles=(IMPORTER_ROLE,),
    )
    assert not is_importer(bot)
