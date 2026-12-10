# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the reverse proxy adds in front of the site (roadmap S16, ADR-0028): the snippet of
``deploy/security.caddy``, run by a real Caddy in a container in front of a stand-in server."""

import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from testcontainers.core.container import DockerContainer

from paroles.settings import Settings

pytestmark = pytest.mark.integration

CADDY_IMAGE = "caddy:2-alpine"
SNIPPET = Path(__file__).resolve().parents[3] / "deploy" / "security.caddy"
# The site of the test: the snippet in front of a server that takes everything.
CADDYFILE = """{
	auto_https off
	admin off
}
import /srv/security.caddy
:8080 {
	import security
	reverse_proxy 127.0.0.1:8081
}
:8081 {
	respond "the site"
}
"""
START = (
    'printf "%s" "$SNIPPET" > /srv/security.caddy && printf "%s" "$CADDYFILE" > /srv/Caddyfile'
    " && caddy run --config /srv/Caddyfile --adapter caddyfile"
)


@pytest.fixture(scope="module")
def proxy() -> Iterator[httpx.Client]:
    container = (
        DockerContainer(CADDY_IMAGE)
        .with_env("SNIPPET", SNIPPET.read_text(encoding="utf-8"))
        .with_env("CADDYFILE", CADDYFILE)
        .with_command(["sh", "-c", START])
        .with_exposed_ports(8080)
    )
    with container:
        address = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(8080)}"
        with httpx.Client(base_url=address, timeout=5) as client:
            for _ in range(100):
                try:
                    client.get("/")
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            else:
                pytest.fail(f"Caddy did not start: {container.get_logs()}")
            yield client


def test_the_proxy_tells_browsers_to_come_back_in_https_for_two_years(proxy: httpx.Client) -> None:
    answer = proxy.get("/")

    assert (answer.status_code, answer.text) == (200, "the site")
    assert answer.headers["strict-transport-security"] == "max-age=63072000"


# The limit of the proxy is the limit of the API: neither lets through what the other refuses.
def test_the_proxy_caps_a_request_body_like_the_api(proxy: httpx.Client) -> None:
    limit = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:unused@localhost:1/unused",  # type: ignore[arg-type]  # parsed
    ).max_body_bytes

    fits = proxy.post("/", content=b"a" * limit)
    too_large = proxy.post("/", content=b"a" * (limit + 1))

    assert fits.status_code == 200
    assert too_large.status_code == 413


def test_the_proxy_does_not_serve_the_metrics(proxy: httpx.Client) -> None:
    assert proxy.get("/metrics").status_code == 404
    assert proxy.get("/metrics/").status_code == 404
