# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a claim search records about itself: the client's fingerprint, the method (roadmap S11)."""

from dataclasses import replace
from typing import Any

from paroles.domain.claims import LlmSystem, MethodVersion, client_fingerprint

IP = "203.0.113.7"  # documentation range (RFC 5737)


# S11-T14
# R14: a client holds a whole IPv6 /64 and draws a new address from it at will.
def test_ipv6_clients_are_counted_by_their_64() -> None:
    def key(address: str) -> str:
        return client_fingerprint(address, salt="salt")

    assert key("2001:db8:1:2::1") == key("2001:db8:1:2:ffff:ffff:ffff:9")
    assert key("2001:db8:1:2::1") == key("2001:0DB8:0001:0002:0000:0000:0000:0001")
    assert key("2001:db8:1:2::1") != key("2001:db8:1:3::1")


def test_ipv4_clients_are_counted_by_their_address() -> None:
    def key(address: str) -> str:
        return client_fingerprint(address, salt="salt")

    assert key("192.0.2.1") != key("192.0.2.2")
    assert key("::ffff:192.0.2.1") == key("192.0.2.1")
    assert key("::ffff:192.0.2.1") != key("::ffff:192.0.2.2")
    assert key("unknown") == key("unknown")  # no address: one shared count


def test_client_fingerprint_is_a_keyed_hash() -> None:
    fingerprint = client_fingerprint(IP, salt="first-salt")

    assert fingerprint == client_fingerprint(IP, salt="first-salt")
    assert fingerprint != client_fingerprint(IP, salt="other-salt")
    assert fingerprint != client_fingerprint("203.0.113.8", salt="first-salt")
    assert IP not in fingerprint
    assert len(fingerprint) == 64
    assert int(fingerprint, 16) >= 0  # hexadecimal


STANCE = LlmSystem(
    engine="mistral", engine_version="mistral-small-2603", prompt_version="stance_v1@1a2b3c4d"
)
SUMMARY = LlmSystem(
    engine="mistral", engine_version="mistral-small-2603", prompt_version="summary_v1@5e6f7a8b"
)


CURRENT = MethodVersion(
    embedder="Qwen/Qwen3-Embedding-0.6B@97b0c61",
    reranker=None,
    passages=20,
    stance=STANCE,
    min_confidence=None,
    conclusion_minimum=3,
    summary=SUMMARY,
)


def method(**changes: Any) -> MethodVersion:
    return replace(CURRENT, **changes)


# S11-T15
def test_method_version_names_every_component_and_has_a_stable_digest() -> None:
    current = method()

    assert current.as_dict() == {
        "retrieval": "hybrid-rrf@2",  # R12: names and stance words
        "embedder": "Qwen/Qwen3-Embedding-0.6B@97b0c61",
        "reranker": None,
        "passages": 20,
        "stance": {
            "engine": "mistral",
            "engine_version": "mistral-small-2603",
            "prompt_version": "stance_v1@1a2b3c4d",
        },
        "min_confidence": None,
        "conclusion": "conclusion@1",
        "conclusion_minimum": 3,
        "min_statement_words": 0,
        "summary": {
            "engine": "mistral",
            "engine_version": "mistral-small-2603",
            "prompt_version": "summary_v1@5e6f7a8b",
        },
    }
    assert MethodVersion.from_dict(current.as_dict()) == current
    assert MethodVersion.from_dict(method(stance=None, summary=None).as_dict()).stance is None
    # The digest names the method in a header: short, stable, changed by any component.
    assert current.digest == method().digest
    assert len(current.digest) == 12
    other_prompt = LlmSystem("mistral", "mistral-small-2603", "stance_v1@ffffffff")
    assert method(stance=other_prompt).digest != current.digest
    assert method(conclusion_minimum=4).digest != current.digest


# R11: statements under a word minimum are left out of the claim search, by its method.
def test_the_word_minimum_of_the_claim_search_is_part_of_its_method() -> None:
    current = method(min_statement_words=10)

    assert current.as_dict()["min_statement_words"] == 10
    assert MethodVersion.from_dict(current.as_dict()) == current
    assert current.digest != method(min_statement_words=0).digest
    # A search stored before R11 left no statement out.
    stored = {
        key: value for key, value in current.as_dict().items() if key != "min_statement_words"
    }
    assert MethodVersion.from_dict(stored).min_statement_words == 0
