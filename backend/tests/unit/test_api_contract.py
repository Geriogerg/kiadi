# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API contract (roadmap R05): errors, headers and stream events a generated client can read.

No database: the claim search is a fake where a test needs one.
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from paroles.api.accounts import signed_in
from paroles.api.app import create_app
from paroles.api.contract import openapi_document
from paroles.api.deps import get_decide_persons, get_search_claim
from paroles.api.errors import Problem
from paroles.application.search_claim import Progress
from paroles.domain.entities import AppUser
from paroles.domain.entry_format import DEFAULT_MAX_TEXT_CHARS, EntryErrorCode, Licence
from paroles.domain.enums import UserKind
from paroles.domain.errors import ConflictError, ProposalRefusal, RateLimitedError
from paroles.domain.ids import SessionId, UserId, uuid7
from paroles.domain.public_checks import PUBLIC_CODES
from paroles.ports.auth import SignedIn
from paroles.settings import Settings

ORIGIN = "http://localhost:3000"
SETTINGS = Settings(
    _env_file=None,
    env="test",
    database_url="postgresql+psycopg://user:unused@localhost:1/unused",
    app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
    api_cors_origins=[ORIGIN],
)


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    """The OpenAPI document of the API."""
    return create_app(SETTINGS).openapi()


def operations(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every operation of the document, by its id."""
    return {
        operation["operationId"]: operation
        for path in document["paths"].values()
        for operation in path.values()
    }


@pytest.fixture
def app() -> FastAPI:
    app = create_app(SETTINGS)

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("internal detail that must not leak")

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_error_responses_carry_noindex(client: httpx.AsyncClient) -> None:
    responses: dict[int, Any] = {
        404: await client.get("/nowhere"),
        422: await client.get("/v1/persons", params={"q": "a"}),
        503: await client.get("/v1/claims/018f0000-0000-7000-8000-000000000000"),
        500: await client.get("/_boom"),
    }

    for status, response in responses.items():
        assert response.status_code == status
        assert response.headers["content-type"] == "application/problem+json"
        assert response.headers.get("x-robots-tag") == "noindex", status
        Problem.model_validate(response.json())  # the body the contract declares, no more


class RateLimitedSearch:
    """A claim search that refuses every new search: the client searched too much."""

    async def submit(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RateLimitedError(retry_after_s=120)


async def test_a_429_is_readable_from_another_origin(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    app.dependency_overrides[get_search_claim] = RateLimitedSearch
    body = {"person_id": str(uuid4()), "hypothesis": "Il faut une hypothèse fictive"}

    response = await client.post("/v1/claims/search", json=body, headers={"Origin": ORIGIN})

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    exposed = {
        name.strip().lower()
        for name in response.headers["access-control-expose-headers"].split(",")
    }
    assert {"retry-after", "x-method-version", "location", "x-request-id"} <= exposed
    assert response.headers["retry-after"] == "120"
    assert Problem.model_validate(response.json()).retry_after_s == 120


class RacedDecisions:
    """Decisions on proposed persons whose write breaks a rule of the database: a bare
    conflict, as a unique index or a check raises it."""

    async def accept(self, *_args: Any, **_kwargs: Any) -> Any:
        raise ConflictError("the write violates constraint uq_person_an_actor_ref")


# Reviews of S25b: every writer of a person holds one lock and checks what it writes, so a
# write the database still refuses is a fault of the site: a 500, reported, never a 409 that
# would send the moderator to read the proposal again and again.
async def test_an_acceptance_the_database_refuses_is_an_error_of_the_site(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    moderator = AppUser(
        id=UserId(uuid7()),
        kind=UserKind.ADMIN,
        handle="modo-fictif",
        created_at=datetime.now(UTC),
        roles=("moderator",),
    )
    app.dependency_overrides[signed_in] = lambda: SignedIn(moderator, SessionId(uuid7()))
    app.dependency_overrides[get_decide_persons] = RacedDecisions
    acceptance = {
        "wikidata_qid": "Q100000002",
        "display_name": "Personne B",
        "kind": "politician",
        "an_actor_ref": None,
        "facts": "Les faits, fictifs.",
        "ground": "Le fondement, fictif.",
    }

    response = await client.post(
        f"/v1/moderation/persons/{uuid4()}/acceptance", json=acceptance, headers={"Origin": ORIGIN}
    )

    assert response.status_code == 500, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert "uq_person" not in response.text


def events(stream: str) -> list[tuple[str, Any]]:
    """The (event, data) of each server-sent event; comments (keep-alive pings) left out."""
    found = []
    for block in stream.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if lines:
            fields = dict(line.split(": ", 1) for line in lines)
            found.append((fields["event"], json.loads(fields["data"])))
    return found


QUERY = SimpleNamespace(
    id=uuid4(), hypothesis_hash="0" * 64, method=SimpleNamespace(digest="method@test")
)


class FailingStream:
    """A search whose stream breaks on something nobody planned for, after a first batch."""

    async def streamable(self, _query_id: Any, **_kwargs: Any) -> Any:
        return QUERY

    async def stream(self, _query_id: Any) -> AsyncIterator[Any]:
        yield Progress(5, 20)
        raise RuntimeError("secret detail of the failure")


async def test_an_unexpected_failure_ends_the_stream_with_an_error_event(
    app: FastAPI, client: httpx.AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    app.dependency_overrides[get_search_claim] = FailingStream

    response = await client.get(f"/v1/claims/{QUERY.id}/stream")

    assert response.status_code == 200
    assert events(response.text) == [
        ("progress", {"classified": 5, "total": 20}),
        ("error", {"code": "internal"}),
    ]
    assert "secret" not in response.text
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    streamed = [line for line in logged if line["event"] == "claim_streamed"]
    assert [line["ending"] for line in streamed] == ["internal"]


def test_every_operation_has_a_short_id(document: dict[str, Any]) -> None:
    # The generated client names its functions and types after them.
    assert set(operations(document)) == {
        "healthz",
        "search_persons",
        "covered_persons",
        "get_person",
        "get_person_topics",
        "get_person_timeline",
        "get_statement",
        "get_statement_revisions",
        "get_methodology",
        "search_claim",
        "stream_claim",
        "get_claim",
        "send_stance_feedback",
        "send_report",
        "send_reply_request",
        "request_sign_up",
        "request_login_link",
        "open_session",
        "get_session",
        "close_session",
        "get_account",
        "accept_terms",
        "export_account",
        "delete_account",
        "submit_contribution",
        "list_contributions",
        "get_contribution",
        "withdraw_contribution",
        "appeal_contribution",
        "upload_batch",
        "propose_person",
        "held_contributions",
        "held_contribution",
        "preview_contribution",
        "approve_contribution",
        "reject_contribution",
        "proposed_persons",
        "proposed_person",
        "preview_person",
        "accept_person",
        "reject_person",
        "statement_appeals",
        "statement_appeal",
        "decide_statement_appeal",
        "open_reports",
        "read_report",
        "act_on_report",
        "reject_report",
        "feedback_cases",
        "review_feedback",
        "moderation_queue",
        "waiting_batches",
        "batch_sheet",
        "batch_entries",
        "accept_batch",
        "refuse_batch",
        "withdraw_batch",
        "restore_batch",
        "uphold_batch",
        "held_imports",
        "held_import",
        "approve_import",
        "reject_import",
        "set_public_profile",
        "get_contributor",
    }


# Every error a route can answer, as problem details: 409 only where a method can change.
ERRORS = {
    "search_claim": {"404", "422", "429", "503"},
    "stream_claim": {"404", "409", "422", "429", "503"},
    "get_claim": {"404", "422", "503"},
    "search_persons": {"422"},
    "covered_persons": {"422"},
    "get_person": {"404", "422"},
    "get_person_topics": {"404", "422"},
    "get_person_timeline": {"404", "422"},
    "get_statement": {"404", "422"},
    "get_statement_revisions": {"404", "422"},
    "send_stance_feedback": {"404", "409", "422", "429"},
    "send_report": {"404", "422", "429", "503"},
    "send_reply_request": {"404", "422", "429", "503"},
    # S19: the account routes that change something refuse another origin (403).
    "request_sign_up": {"403", "409", "422", "429", "503"},
    "request_login_link": {"403", "422", "429", "503"},
    "open_session": {"403", "409", "410", "422", "503"},
    "get_session": {"503"},
    "close_session": {"403", "503"},
    "get_account": {"401", "503"},
    "accept_terms": {"401", "403", "409", "422", "503"},
    "export_account": {"401", "403", "503"},
    "delete_account": {"401", "403", "422", "503"},
    # S20: the contributions of the account of the session.
    "submit_contribution": {"401", "403", "409", "422", "429", "503"},
    "list_contributions": {"401", "422", "503"},
    "get_contribution": {"401", "404", "422", "503"},
    "withdraw_contribution": {"401", "403", "404", "409", "422", "503"},
    # S25c: the contributor appeals a decision.
    "appeal_contribution": {"401", "403", "404", "409", "422", "503"},
    # S37: an importer uploads a file of entries; a body over its limit is answered 413.
    "upload_batch": {"401", "403", "409", "413", "422", "429", "503"},
    # S24: a person proposed by the account of the session.
    "propose_person": {"401", "403", "409", "422", "429", "503"},
    # S24: the public profile of a contributor.
    "get_contributor": {"404", "422"},
}


@pytest.mark.parametrize("operation_id", sorted(ERRORS))
def test_every_claim_route_declares_its_errors(document: dict[str, Any], operation_id: str) -> None:
    responses = operations(document)[operation_id]["responses"]

    errors = {status for status in responses if status[0] in "45"}

    assert errors == ERRORS[operation_id]
    for status in errors:
        assert responses[status]["content"] == {
            "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
        }


# S12: a label that holds its limit of feedback answers 429 with no time to wait for.
def test_a_full_label_declares_no_retry_after(document: dict[str, Any]) -> None:
    found = operations(document)

    assert "headers" not in found["send_stance_feedback"]["responses"]["429"]
    assert "Retry-After" in found["search_claim"]["responses"]["429"]["headers"]


def test_the_problem_and_the_headers_are_declared(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]
    found = operations(document)

    assert set(schemas["Problem"]["properties"]) == {
        "type",
        "title",
        "status",
        "instance",
        "detail",
        "request_id",
        "errors",
        "retry_after_s",
        "existing_id",
    }
    assert "HTTPValidationError" not in schemas  # FastAPI's, a body the API never sends
    search = found["search_claim"]["responses"]
    for operation_id in (
        "search_claim",
        "stream_claim",
        "send_report",
        "send_reply_request",
        "request_sign_up",
        "request_login_link",
        "submit_contribution",
        "propose_person",
        "upload_batch",
    ):
        assert set(found[operation_id]["responses"]["429"]["headers"]) == {"Retry-After"}
    assert set(search["202"]["headers"]) == {"Location", "X-Method-Version"}
    for operation_id in ("stream_claim", "get_claim"):
        assert set(found[operation_id]["responses"]["200"]["headers"]) == {"X-Method-Version"}


def test_every_component_has_a_short_name(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]

    # FastAPI renames two models of one name after their modules: the client would get both.
    assert [name for name in schemas if "__" in name] == []
    # A passage of a search shows the licence of its source, as a statement page does.
    assert "license" in schemas["PassageSourceOut"]["properties"]
    assert "license" in schemas["SourceOut"]["properties"]


def ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{name}"}


# Each event of the claim stream, and the model of its data.
STREAM_EVENTS = {
    "passage_classified": "ClaimPassageOut",
    "progress": "ProgressOut",
    "conclusion": "ConclusionOut",  # or null: too few passages to conclude
    "summary": "SummaryOut",
    "done": "DoneOut",
    "error": "ErrorOut",
}


def test_every_stream_event_has_a_schema(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]
    union = schemas["ClaimStreamEvent"]
    stream = operations(document)["stream_claim"]["responses"]["200"]["content"]

    assert union["discriminator"]["propertyName"] == "event"
    assert set(union["discriminator"]["mapping"]) == set(STREAM_EVENTS)
    for name, payload in STREAM_EVENTS.items():
        variant = schemas[union["discriminator"]["mapping"][name].rsplit("/", 1)[1]]
        assert variant["properties"]["event"]["const"] == name
        assert set(variant["required"]) == {"event", "data"}
        data = variant["properties"]["data"]
        assert ref(payload) in [data, *data.get("anyOf", [])]
    assert stream["text/event-stream"]["itemSchema"] == ref("ClaimStreamEvent")


def closed_list(schema: dict[str, Any]) -> set[str]:
    """The values a string may take, whether nullable or the keys of a mapping."""
    for option in [schema, *schema.get("anyOf", []), schema.get("propertyNames", {})]:
        if "enum" in option:
            return set(option["enum"])
    raise AssertionError(f"not a closed list: {schema}")


def test_every_reason_code_is_a_closed_list(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]
    unclassified = {"budget", "error", "unavailable", "pending"}

    assert closed_list(schemas["ClaimPassageOut"]["properties"]["unclassified"]) == unclassified
    assert closed_list(schemas["StatsOut"]["properties"]["unclassified"]) == unclassified
    assert closed_list(schemas["SummaryOut"]["properties"]["reason"]) == {
        "no_passages",
        "budget",
        "invalid",
        "error",
        "outdated",
        "unavailable",
    }
    assert closed_list(schemas["ErrorOut"]["properties"]["code"]) == {
        "classifier_refused",
        "internal",
    }


# S24-A1 (criterion 2): the site has a sentence in plain French for every reason a proposal is
# refused and every check code a contributor reads. Both are closed lists of the contract: the
# generated types make a missing sentence an error of the site's build (src/i18n/fr.ts).
def test_the_refusals_and_the_check_codes_of_a_contribution_are_closed_lists(
    document: dict[str, Any],
) -> None:
    schemas = document["components"]["schemas"]

    assert set(schemas["ProposalRefusal"]["enum"]) == {reason.value for reason in ProposalRefusal}
    assert ref("PublicCheckCode") in schemas["CheckOut"]["properties"]["code"]["anyOf"]
    assert set(schemas["PublicCheckCode"]["enum"]) == PUBLIC_CODES


# S37-a82: the site says each error of a refused file in words; its codes are a closed list the
# client is generated with, as the licences a batch declares.
def test_the_codes_of_a_file_report_are_a_closed_list(document: dict[str, Any]) -> None:
    schemas = document["components"]["schemas"]

    assert set(schemas["EntryErrorCode"]["enum"]) == {code.value for code in EntryErrorCode}
    assert set(schemas["Licence"]["enum"]) == {licence.value for licence in Licence}


CONTRACT = Path(__file__).parents[3] / "docs" / "schemas" / "openapi.json"


# Review of S25a: an approval sends back the words to publish; the longest a contribution may
# hold must fit, with the page's own characters around them.
def test_an_approval_takes_the_longest_words_a_contribution_may_hold(
    document: dict[str, Any],
) -> None:
    approval = document["components"]["schemas"]["ApprovalIn"]["properties"]
    proposal = document["components"]["schemas"]["ContributionIn"]["properties"]

    assert proposal["text"]["maxLength"] == DEFAULT_MAX_TEXT_CHARS
    assert approval["expected_text"]["maxLength"] > DEFAULT_MAX_TEXT_CHARS


def test_the_openapi_document_matches_its_snapshot() -> None:
    # The client is generated from this file (make gen-api): a change of the API that is not
    # exported there would leave the frontend reading an older contract.
    assert CONTRACT.exists(), "run make gen-api"
    assert json.loads(CONTRACT.read_text("utf-8")) == openapi_document(), (
        "the API changed: run make gen-api, then commit docs/schemas/openapi.json "
        "and frontend/src/lib/api"
    )
