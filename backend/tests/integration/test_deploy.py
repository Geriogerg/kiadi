# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reverse proxy of the staging server (roadmap S16 and S17, ADR-0028, ADR-0029).

``deploy/Caddyfile`` as written, with ``deploy/security.caddy``, in a real Caddy at the version
of ``docker-compose.prod.yml``. Two small servers stand in for the API and the site on a Docker
network, under their names in production (``api``, ``web``): each answers with its name, the
path it was asked and the ``X-Forwarded-For`` it received. Only the address of the site differs
from production (plain http on a port, instead of a domain in https).
"""

import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import yaml
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network

from paroles.settings import Settings

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT / "deploy"
USER, PASSWORD = "relecteur", "staging-test-only"
STANDIN_IMAGE = "python:3.13.18-slim"
# A stand-in server: the API or the site, by the name it is given.
STANDIN = r"""
import json, socket, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROLE, PORT = sys.argv[1], int(sys.argv[2])
# A stream /v1/stream/<name> waits after its first event until /v1/release/<name> is asked.
released = {}

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status, body, kind="application/json"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.do_GET()

    def do_GET(self):
        if self.path.startswith("/v1/broken"):
            self.connection.shutdown(socket.SHUT_RDWR)
            self.close_connection = True
            return
        if self.path.startswith("/v1/release/"):
            released.setdefault(self.path.rsplit("/", 1)[1], threading.Event()).set()
            self._send(200, "{}")
            return
        if self.path.startswith("/v1/stream/"):
            release = released.setdefault(self.path.rsplit("/", 1)[1], threading.Event())
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(b"data: first\n\n")
            self.wfile.flush()
            release.wait(30)
            self.wfile.write(b"data: last\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        self._send(200, json.dumps({
            "upstream": ROLE, "path": self.path,
            "forwarded_for": self.headers.get("X-Forwarded-For"),
        }))

ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
"""
START_CADDY = (
    'export STAGING_PASSWORD_HASH="$(caddy hash-password --plaintext "$STAGING_PASSWORD")"'
    " && caddy run --config /etc/caddy/Caddyfile --adapter caddyfile"
)


def caddy_image() -> str:
    """The Caddy of the production file: the test runs what the server runs."""
    compose = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    image: str = compose["services"]["caddy"]["image"]
    return image


@dataclass(frozen=True)
class Staging:
    client: httpx.Client
    caddy: DockerContainer

    def logs(self) -> str:
        out, err = self.caddy.get_logs()
        return out.decode() + err.decode()


def _standin(network: Network, role: str, port: int) -> DockerContainer:
    container = DockerContainer(STANDIN_IMAGE).with_command(
        ["python", "-c", STANDIN, role, str(port)]
    )
    return container.with_network(network).with_network_aliases(role)


@pytest.fixture(scope="module")
def staging() -> Iterator[Staging]:
    with Network() as network, _standin(network, "api", 8000), _standin(network, "web", 3000):
        caddy = (
            DockerContainer(caddy_image())
            .with_network(network)
            .with_volume_mapping(str(DEPLOY / "Caddyfile"), "/etc/caddy/Caddyfile", "ro")
            .with_volume_mapping(str(DEPLOY / "security.caddy"), "/etc/caddy/security.caddy", "ro")
            .with_env("SITE_ADDRESS", ":8080")
            .with_env("ACME_EMAIL", "acme@example.org")
            .with_env("STAGING_USER", USER)
            .with_env("STAGING_PASSWORD", PASSWORD)
            .with_command(["sh", "-c", START_CADDY])
            .with_exposed_ports(8080)
        )
        with caddy:
            address = f"http://{caddy.get_container_host_ip()}:{caddy.get_exposed_port(8080)}"
            with httpx.Client(base_url=address, timeout=10) as client:
                for _ in range(100):
                    try:
                        if client.get("/healthz").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.2)
                else:
                    pytest.fail(f"the staging did not start: {caddy.get_logs()}")
                yield Staging(client, caddy)


AUTH = (USER, PASSWORD)


# ADR-0011: until the legal checklist is done, only a staging behind a password. The health
# check stays open: it says only whether the API reaches its database, and the deploy reads it.
def test_the_staging_asks_for_a_password_except_for_the_health_check(staging: Staging) -> None:
    for path in ("/", "/recherche", "/v1/persons", "/docs"):
        answer = staging.client.get(path)
        assert answer.status_code == 401, path
        assert answer.headers["www-authenticate"].startswith("Basic"), path
    assert staging.client.get("/", auth=(USER, "wrong")).status_code == 401

    health = staging.client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["upstream"] == "api"


def test_the_staging_routes_the_api_and_the_site(staging: Staging) -> None:
    routes = {
        "/v1/persons?q=x": "api",
        "/v1/claims/search": "api",
        "/": "web",
        "/recherche": "web",
        "/personne/1": "web",
        "/openapi.json": "web",
    }

    for path, upstream in routes.items():
        answer = staging.client.get(path, auth=AUTH)
        assert answer.status_code == 200, path
        assert answer.json() == answer.json() | {"upstream": upstream, "path": path}, path


def test_the_staging_keeps_hsts_and_the_body_cap(staging: Staging) -> None:
    limit = Settings(_env_file=None).max_body_bytes

    fits = staging.client.post("/v1/reports", content=b"a" * limit, auth=AUTH)
    too_large = staging.client.post("/v1/reports", content=b"a" * (limit + 1), auth=AUTH)

    assert fits.status_code == 200
    assert fits.headers["strict-transport-security"] == "max-age=63072000"
    assert too_large.status_code == 413


# S37-a40: the upload of a file of entries alone takes a larger body through the proxy, as in
# the API (PAROLES_IMPORT_UPLOAD_MAX_BYTES); every other route keeps the common limit.
def test_only_the_upload_route_takes_a_larger_body_through_the_proxy(staging: Staging) -> None:
    settings = Settings(_env_file=None)
    limit, upload = settings.max_body_bytes, settings.import_upload_max_bytes

    def post(path: str, size: int) -> int:
        return staging.client.post(path, content=b"a" * size, auth=AUTH).status_code

    assert post("/v1/imports?licence=cc-by-4.0", limit + 1) == 200
    assert post("/v1/imports", upload) == 200
    assert post("/v1/imports", upload + 1) == 413
    assert post("/v1/imports/autre", limit + 1) == 413
    assert post("/v1/reports", limit + 1) == 413


# The metrics are read from inside the network, never through the proxy, even when the API
# itself would serve them.
def test_the_metrics_stay_closed_even_when_the_api_serves_them(staging: Staging) -> None:
    for path in ("/metrics", "/metrics/", "/metrics/x"):
        assert staging.client.get(path, auth=AUTH).status_code == 404, path


# The API counts a client by its address (rate limits, R14): the proxy tells it the address it
# sees, never one the client wrote.
def test_a_client_cannot_choose_its_forwarded_address(staging: Staging) -> None:
    answer = staging.client.get(
        "/v1/persons", auth=AUTH, headers={"X-Forwarded-For": "203.0.113.7"}
    )

    forwarded = answer.json()["forwarded_for"]
    assert forwarded
    assert "203.0.113.7" not in forwarded


# The results of a search arrive as a stream (S11): each event reaches the reader when the API
# sends it, not when the stream ends. The stand-in sends one event, then waits to be released.
def test_a_stream_reaches_the_browser_before_it_ends(staging: Staging) -> None:
    lines = []
    with staging.client.stream("GET", "/v1/stream/guard", auth=AUTH) as stream:
        events = (line for line in stream.iter_lines() if line)
        lines.append(next(events))
        staging.client.get("/v1/release/guard", auth=AUTH)
        lines.extend(events)

    assert lines == ["data: first", "data: last"]


# R14 and /confidentialite: no client address and no hypothesis in the logs. Caddy writes no
# access log, but its error log describes the request of each error (address, path and query,
# headers): an API restarting at a deploy (502), a wrong password, a reader leaving mid-stream.
def test_the_proxy_writes_no_client_address_nor_request_in_its_logs(staging: Staging) -> None:
    marker = "hypothese-temoin-7f3a"
    seen = staging.client.get("/v1/persons", auth=AUTH).json()["forwarded_for"]

    assert staging.client.get(f"/v1/broken?q={marker}", auth=AUTH).status_code == 502
    assert staging.client.get(f"/recherche?q={marker}", auth=(USER, "wrong")).status_code == 401
    with staging.client.stream("GET", f"/v1/stream/leave?q={marker}", auth=AUTH) as stream:
        next(line for line in stream.iter_lines() if line)
    staging.client.get("/v1/release/leave", auth=AUTH)
    time.sleep(1)

    logs = staging.logs()
    # The errors are still reported, without their request.
    assert '"status":502' in logs
    assert marker not in logs
    assert seen not in logs
    assert USER not in logs
