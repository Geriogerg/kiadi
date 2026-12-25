# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

import httpx
import pytest
import structlog
from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel, ConfigDict

import paroles.api
from paroles.api import deps
from paroles.api.app import create_app
from paroles.api.deps import get_database_check, get_decide_persons, get_session_token
from paroles.api.errors import PROBLEM_JSON
from paroles.api.security import require_trusted_origin
from paroles.settings import Settings

ORIGIN = "http://localhost:3000"


class _Note(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


def _database_check(*, up: bool):
    async def check() -> bool:
        return up

    return lambda: check


@pytest.fixture
def app() -> FastAPI:
    settings = Settings(
        _env_file=None,
        env="test",
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",
        app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
        api_cors_origins=[ORIGIN],
    )
    app = create_app(settings)
    app.dependency_overrides[get_database_check] = _database_check(up=True)

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("internal detail that must not leak")

    @app.get("/_items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @app.get("/_stream")
    async def stream() -> StreamingResponse:
        async def body() -> AsyncIterator[str]:
            yield str(structlog.contextvars.get_contextvars().get("request_id"))

        return StreamingResponse(body())

    @app.post("/_notes")
    async def note(note: _Note) -> dict[str, int]:
        return {"length": len(note.text)}

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_healthz_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok"}


async def test_healthz_degraded_when_database_is_down(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    app.dependency_overrides[get_database_check] = _database_check(up=False)

    response = await client.get("/healthz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "db": "error"}


async def test_response_carries_a_generated_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert len(response.headers["X-Request-ID"]) == 32


# S16-C4: what runs while an answer is streamed (the calls to the LLM of a search) still knows
# the id of its request: the trace of a call is found by it.
async def test_a_streamed_answer_still_knows_its_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/_stream")

    assert response.text == response.headers["X-Request-ID"]


async def test_safe_incoming_request_id_is_kept(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"


async def test_unsafe_incoming_request_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})

    assert response.headers["X-Request-ID"] != "bad id\twith spaces"
    assert len(response.headers["X-Request-ID"]) == 32


async def test_not_found_is_problem_json(client: httpx.AsyncClient) -> None:
    response = await client.get("/nope", headers={"X-Request-ID": "req-1"})

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "instance": "/nope",
        "detail": "Not Found",
        "request_id": "req-1",
    }


async def test_validation_error_is_problem_json_without_echoing_input(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_items/not-a-number")

    body = response.json()
    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert body["errors"][0]["loc"] == ["path", "item_id"]
    assert "input" not in body["errors"][0]
    assert "not-a-number" not in str(body["errors"])


async def test_validation_error_never_echoes_the_name_of_an_unknown_field(
    client: httpx.AsyncClient,
) -> None:
    # The name of a field the route does not know is written by the sender, like a value.
    sent = {"text": "x", "camille@example.org": "y", "mot de passe temoin": "z"}

    response = await client.post("/_notes", json=sent)

    body = response.json()
    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert [(error["loc"], error["type"]) for error in body["errors"]] == [
        (["body"], "extra_forbidden"),
        (["body"], "extra_forbidden"),
    ]
    assert "camille" not in response.text
    assert "temoin" not in response.text
    # A field the route knows is still named: the route wrote that name, not the sender.
    missing = await client.post("/_notes", json={})
    assert missing.json()["errors"][0]["loc"] == ["body", "text"]


async def test_unhandled_error_is_problem_json_without_internal_detail(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_boom")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["title"] == "Internal Server Error"
    assert "internal detail" not in response.text


async def test_cors_allows_configured_origin_only(client: httpx.AsyncClient) -> None:
    allowed = await client.get("/healthz", headers={"Origin": ORIGIN})
    refused = await client.get("/healthz", headers={"Origin": "http://elsewhere.example"})

    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-origin" not in refused.headers


# --- S16-F: security headers, strict CORS, bounded bodies (ADR-0028) ---

API_POLICY = "default-src 'none'; frame-ancestors 'none'"


# S16-F1: the API answers data, never a page: nothing it sends may be run, framed or sniffed.
async def test_every_answer_forbids_sniffing_and_framing(client: httpx.AsyncClient) -> None:
    answers = [
        await client.get("/healthz"),
        await client.get("/nowhere"),
        await client.post("/_notes", json={"unknown": 1}),
        await client.get("/_boom"),
        await client.get("/openapi.json"),
    ]

    assert [answer.status_code for answer in answers] == [200, 404, 422, 500, 200]
    for answer in answers:
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["content-security-policy"] == API_POLICY
        assert answer.headers["referrer-policy"] == "no-referrer"


# S16-F1: the interactive documentation is a page with scripts: a development tool only.
async def test_the_interactive_documentation_is_not_served_in_production() -> None:
    def served(env: str) -> FastAPI:
        return create_app(
            Settings(
                _env_file=None,
                env=env,  # type: ignore[arg-type]  # parsed
                database_url="postgresql+psycopg://user:unused@localhost:1/unused",
                app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
                api_cors_origins=["https://paroles.example"],
                fingerprint_salt="not-a-real-salt",
                pii_key=Fernet.generate_key().decode(),  # made for this test
                mail_backend="smtp",
                smtp_host="smtp.example.org",
                mail_from="ne-pas-repondre@example.org",
                public_site_url="https://paroles.example",
                alert_email="exploitation@example.org",
                auth_secret="not-a-real-account-key",
            )
        )

    async def get(app: FastAPI, path: str) -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    production, development = served("prod"), served("dev")

    assert [(await get(production, path)).status_code for path in ("/docs", "/redoc")] == [404] * 2
    assert (await get(production, "/openapi.json")).status_code == 200
    page = await get(development, "/docs")
    assert page.status_code == 200
    # Its scripts come from elsewhere: the policy of the data answers would leave it blank.
    assert "content-security-policy" not in page.headers
    assert page.headers["x-content-type-options"] == "nosniff"


# S16-F2
async def test_cors_allows_only_the_methods_and_headers_the_site_uses(
    client: httpx.AsyncClient,
) -> None:
    def preflight(method: str, headers: str = "content-type") -> dict[str, str]:
        return {
            "Origin": ORIGIN,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        }

    post = await client.options("/_notes", headers=preflight("POST"))
    get = await client.options("/healthz", headers=preflight("GET"))
    delete = await client.options("/_notes", headers=preflight("DELETE"))
    put = await client.options("/_notes", headers=preflight("PUT"))
    with_account = await client.options("/_notes", headers=preflight("POST", "authorization"))
    elsewhere = await client.options(
        "/_notes", headers=preflight("POST") | {"Origin": "http://elsewhere.example"}
    )

    assert [answer.status_code for answer in (post, get)] == [200, 200]
    assert post.headers["access-control-allow-origin"] == ORIGIN
    assert sorted(post.headers["access-control-allow-methods"].split(", ")) == ["GET", "POST"]
    assert [answer.status_code for answer in (delete, put, with_account, elsewhere)] == [400] * 4
    # S19 (ADR-0032): the site sends its session cookie; a page of another origin may not (its
    # preflight was refused above, and it is not named as an allowed origin).
    assert post.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in elsewhere.headers


# S19 (ADR-0032): the answer to the site's own fetch may be read with its cookie; another
# origin's may not.
async def test_cors_lets_the_site_send_its_session_cookie(client: httpx.AsyncClient) -> None:
    site = await client.get("/healthz", headers={"Origin": ORIGIN})
    elsewhere = await client.get("/healthz", headers={"Origin": "http://elsewhere.example"})

    assert site.headers["access-control-allow-credentials"] == "true"
    assert site.headers["access-control-allow-origin"] == ORIGIN
    # Starlette sends allow-credentials to everyone; a browser still keeps the answer from a page
    # its allow-origin does not name.
    assert "access-control-allow-origin" not in elsewhere.headers


# S19 (ADR-0032): the defence of the account routes against a page of another site that would
# post with the reader's cookie (SameSite=Lax already keeps it from a cross-site fetch; this
# also covers a sibling host of the same site). No Origin at all is refused too: every browser
# sends one with a POST.
@pytest.mark.parametrize(
    ("origin", "status"),
    [
        (ORIGIN, 200),
        ("http://localhost:3000", 200),
        ("https://paroles.example", 200),  # the public site, outside the CORS origins
        ("http://elsewhere.example", 403),
        ("http://localhost:3001", 403),
        ("null", 403),
        (None, 403),
    ],
)
async def test_an_account_request_must_come_from_the_site(origin: str | None, status: int) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            env="test",
            database_url="postgresql+psycopg://user:unused@localhost:1/unused",
            app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
            api_cors_origins=[ORIGIN],
            public_site_url="https://paroles.example/",
        )
    )

    @app.post("/_guarded", dependencies=[Depends(require_trusted_origin)])
    async def guarded() -> dict[str, bool]:
        return {"done": True}

    sent = {} if origin is None else {"Origin": origin}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        answer = await client.post("/_guarded", headers=sent)

    assert answer.status_code == status
    if status == 403:
        assert answer.headers["content-type"] == PROBLEM_JSON
        assert "elsewhere" not in answer.text  # what was sent is not echoed


def _limited(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def small_bodies() -> FastAPI:
    app = create_app(
        Settings(
            _env_file=None,
            env="test",
            database_url="postgresql+psycopg://user:unused@localhost:1/unused",
            app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
            max_body_bytes=1024,
            reply_max_chars=200,
            contribution_max_quote_chars=200,
            import_upload_max_bytes=4096,
        )
    )
    app.state.read = 0

    @app.post("/_notes")
    async def note(note: _Note) -> dict[str, int]:
        app.state.read += 1
        return {"length": len(note.text)}

    return app


# S16-F4: a body is refused on what it declares, before a byte of it is read.
async def test_a_body_over_the_limit_is_refused_before_it_is_read(small_bodies: FastAPI) -> None:
    async with _limited(small_bodies) as client:
        fits = await client.post("/_notes", json={"text": "a" * 900})
        too_large = await client.post("/_notes", json={"text": "a" * 2000})

    assert fits.status_code == 200
    assert too_large.status_code == 413
    assert too_large.headers["content-type"] == PROBLEM_JSON
    problem = too_large.json()
    assert problem["title"] == "Content Too Large"
    assert problem["request_id"] == too_large.headers["X-Request-ID"]
    assert "1024" in problem["detail"]
    assert small_bodies.state.read == 1


# S37-a39: the upload of a file of entries alone takes a larger body; every other route keeps
# its limit, the upload's path too for another method.
async def test_the_upload_route_alone_takes_a_larger_body(small_bodies: FastAPI) -> None:
    ndjson = {"Content-Type": "application/x-ndjson"}
    async with _limited(small_bodies) as client:
        fits = await client.post("/v1/imports", content=b"a" * 3000, headers=ndjson)
        too_large = await client.post("/v1/imports", content=b"a" * 5000, headers=ndjson)
        other_route = await client.post("/_notes", json={"text": "a" * 2000})
        other_method = await client.put("/v1/imports", content=b"a" * 3000)

    assert fits.status_code != 413  # refused later: no session
    assert too_large.status_code == 413
    assert "4096" in too_large.json()["detail"]
    assert other_route.status_code == 413
    assert other_method.status_code == 413


# S16-F5: a body sent in pieces declares no length: it is cut when it passes the limit.
async def test_a_body_that_hides_its_length_is_cut_at_the_limit(small_bodies: FastAPI) -> None:
    async def pieces(total: int) -> AsyncIterator[bytes]:
        yield b'{"text": "'
        for _ in range(total // 100):
            yield b"a" * 100
        yield b'"}'

    json_body = {"Content-Type": "application/json"}
    async with _limited(small_bodies) as client:
        fits = await client.post("/_notes", content=pieces(900), headers=json_body)
        too_large = await client.post("/_notes", content=pieces(5000), headers=json_body)

    assert fits.status_code == 200
    assert "content-length" not in fits.request.headers
    assert too_large.status_code == 413
    assert too_large.headers["content-type"] == PROBLEM_JSON
    assert small_bodies.state.read == 1


def _calls(dependant: Dependant) -> set[Any]:
    """Every function a route's dependencies call, at any depth."""
    found = {dependant.call}
    for sub in dependant.dependencies:
        found |= _calls(sub)
    return found


# S19 (ADR-0032, 8): a search, a notice, a request for a right of reply or feedback is never tied
# to an account: no route but those of the account and of its contributions (S20) reads the
# session cookie, and only get_session_token reads a cookie at all.
def test_only_the_session_routes_read_the_session(app: FastAPI) -> None:
    # FastAPI keeps an included router whole in app.routes: its routes, as the OpenAPI document
    # lists them.
    reading = {
        (method, context.path)
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute)
        and get_session_token in _calls(context.original_route.dependant)
        for method in context.methods or ()
    }

    assert reading == {
        ("GET", "/v1/auth/session"),
        ("POST", "/v1/auth/logout"),
        ("GET", "/v1/account"),
        ("POST", "/v1/account/terms"),
        ("POST", "/v1/account/export"),
        ("POST", "/v1/account/profile"),
        ("POST", "/v1/account/deletion"),
        ("POST", "/v1/contributions"),
        ("GET", "/v1/contributions"),
        ("GET", "/v1/contributions/{contribution_id}"),
        ("POST", "/v1/contributions/{contribution_id}/withdrawal"),
        ("POST", "/v1/contributions/{contribution_id}/appeal"),
        ("POST", "/v1/imports"),  # S37: an importer's file of entries
        ("POST", "/v1/persons"),
        ("GET", "/v1/moderation/contributions"),
        ("GET", "/v1/moderation/contributions/{contribution_id}"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/preview"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/approval"),
        ("POST", "/v1/moderation/contributions/{contribution_id}/rejection"),
        ("GET", "/v1/moderation/persons"),
        ("GET", "/v1/moderation/persons/{contribution_id}"),
        ("POST", "/v1/moderation/persons/{contribution_id}/preview"),
        ("POST", "/v1/moderation/persons/{contribution_id}/acceptance"),
        ("POST", "/v1/moderation/persons/{contribution_id}/rejection"),
        ("GET", "/v1/moderation/appeals"),
        ("GET", "/v1/moderation/appeals/{appeal_id}"),
        ("POST", "/v1/moderation/appeals/{appeal_id}/decision"),
        ("GET", "/v1/moderation/reports"),
        ("POST", "/v1/moderation/reports/{report_id}/reading"),
        ("POST", "/v1/moderation/reports/{report_id}/action"),
        ("POST", "/v1/moderation/reports/{report_id}/rejection"),
        ("GET", "/v1/moderation/feedback"),
        ("POST", "/v1/moderation/feedback/{feedback_id}/review"),
        ("GET", "/v1/moderation/queue"),
        ("GET", "/v1/moderation/batches"),
        ("GET", "/v1/moderation/batches/{batch_id}"),
        ("GET", "/v1/moderation/batches/{batch_id}/entries"),
        ("POST", "/v1/moderation/batches/{batch_id}/approval"),
        ("POST", "/v1/moderation/batches/{batch_id}/refusal"),
        ("POST", "/v1/moderation/batches/{batch_id}/withdrawal"),
        ("POST", "/v1/moderation/batches/{batch_id}/restoration"),
        ("POST", "/v1/moderation/batches/{batch_id}/upholding"),
        ("GET", "/v1/moderation/imports"),
        ("GET", "/v1/moderation/imports/{contribution_id}"),
        ("POST", "/v1/moderation/imports/{contribution_id}/approval"),
        ("POST", "/v1/moderation/imports/{contribution_id}/rejection"),
    }
    api = Path(paroles.api.__file__).parent
    assert [path.name for path in sorted(api.glob("*.py")) if "cookies" in path.read_text()] == [
        "deps.py"
    ]


# Review of S25b: the Wikidata of the moderation of persons is made at its first use. Two first
# requests at once make one client, the one the moderation reads with and the app closes.
async def test_two_first_requests_make_one_wikidata_client_which_the_app_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[httpx.AsyncClient] = []

    def slow_build(settings: Settings) -> tuple[Any, httpx.AsyncClient]:
        time.sleep(0.2)  # as making a client with its TLS context: long enough to meet
        client = httpx.AsyncClient()
        made.append(client)
        return object(), client

    monkeypatch.setattr(deps, "build_directory", slow_build)
    app = create_app(
        Settings(
            _env_file=None,
            env="test",
            database_url="postgresql+psycopg://user:unused@localhost:1/unused",
            app_database_url="postgresql+psycopg://paroles_app:unused@localhost:1/unused",
            pii_key=Fernet.generate_key().decode(),  # made for this test
        )
    )

    @app.get("/_persons")
    async def persons(decide: Annotated[Any, Depends(get_decide_persons)]) -> dict[str, int]:
        return {"moderation": id(decide)}

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first, second = await asyncio.gather(client.get("/_persons"), client.get("/_persons"))
        assert first.json() == second.json()
        assert len(made) == 1
        assert app.state.directory_client is made[0]
    assert made[0].is_closed
