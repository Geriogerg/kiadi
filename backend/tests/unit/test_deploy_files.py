# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of the production server, read as data (roadmap S17, ADR-0029).

``docker-compose.prod.yml``, ``deploy/env.example`` and what goes with them. The stack tests
(``backend/tests/stack``) run them; these keep their rules where a run would not notice a change.
"""

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from paroles.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
LONG_RUNNING = ("db", "api", "web", "caddy")
GIB = 1024**3


def _compose(name: str = "docker-compose.prod.yml") -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    return loaded


def _services() -> dict[str, dict[str, Any]]:
    services: dict[str, dict[str, Any]] = _compose()["services"]
    return services


def _environment(service: dict[str, Any]) -> dict[str, str]:
    environment = service.get("environment", {})
    assert isinstance(environment, dict), "environment as a mapping"
    return {key: str(value) for key, value in environment.items()}


def _bytes(size: str) -> int:
    number, unit = re.fullmatch(r"(\d+)([mg])", size).groups()  # type: ignore[union-attr]  # checked by the test
    return int(number) * (GIB if unit == "g" else 1024**2)


def test_only_the_proxy_listens_outside() -> None:
    services = _services()

    published = {name for name, service in services.items() if "ports" in service}
    assert published == {"caddy"}
    assert services["caddy"]["ports"] == [
        "${HTTP_PORT:-80}:80",
        "${HTTPS_PORT:-443}:443",
        "${HTTPS_PORT:-443}:443/udp",
    ]


# R14: the API counts a client by its address, which uvicorn takes from X-Forwarded-For only
# when the proxy sends it. One process: the cap on open streams lives in its memory (S16).
def test_the_api_trusts_the_forwarded_address_of_the_proxy_only() -> None:
    services = _services()
    command = services["api"]["command"]
    caddy_address = services["caddy"]["networks"]["edge"]["ipv4_address"]

    assert command[:2] == ["uvicorn", "paroles.asgi:create_app"]
    assert "--no-access-log" in command
    assert command[command.index("--forwarded-allow-ips") + 1] == caddy_address
    assert "--workers" not in command
    assert not any("FORWARDED_ALLOW_IPS" in key for key in _environment(services["api"]))
    # Caddy keeps an idle connection to its upstream for 2 minutes: uvicorn must not close it
    # first, or a request sent on it at that moment gets a 502.
    assert int(command[command.index("--timeout-keep-alive") + 1]) > 120


# The owner's password reaches the database and the migrations, nothing else; the migrations
# get only the two addresses they need (no production check: they start no application).
def test_only_the_migrations_hold_the_owner_password() -> None:
    services = _services()

    assert not [name for name, service in services.items() if "env_file" in service]
    holders = {
        name
        for name, service in services.items()
        if "${POSTGRES_PASSWORD" in yaml.safe_dump(service.get("environment", {}))
    }
    assert holders == {"db", "migrate"}
    assert set(_environment(services["migrate"])) == {
        "PAROLES_DATABASE_URL",
        "PAROLES_APP_DATABASE_URL",
    }
    # One password for the role: the migrations set it, the application logs in with it.
    app_urls = {
        _environment(services[name])["PAROLES_APP_DATABASE_URL"]
        for name in ("migrate", "api", "ops")
    }
    assert len(app_urls) == 1


def test_the_api_starts_after_the_migrations() -> None:
    services = _services()

    assert services["api"]["depends_on"]["migrate"]["condition"] == (
        "service_completed_successfully"
    )
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert services["migrate"]["restart"] == "no"
    for name in LONG_RUNNING:
        assert services[name]["restart"] == "unless-stopped", name
    for name in ("db", "api", "web"):
        assert "test" in services[name]["healthcheck"], name


def _dockerfiles() -> list[Path]:
    return sorted(
        path
        for path in ROOT.glob("**/Dockerfile")
        if "node_modules" not in path.parts and ".venv" not in path.parts
    )


def _test_images() -> dict[str, str]:
    """The images the tests pull; not those they build themselves (tag ``stack-test``)."""
    images = {}
    for path in (ROOT / "backend" / "tests").rglob("*.py"):
        for name, image in re.findall(
            r'^(\w*IMAGE)\s*=\s*"([^"]+)"', path.read_text(encoding="utf-8"), re.M
        ):
            if not image.endswith(":stack-test"):
                images[f"{path.name}:{name}"] = image
    return images


# An image named by a floating tag changes under the server, the CI and the tests without a
# commit: pgvector:pg18 moved to pgvector 1.0.0 on 2026-12-08.
def test_every_image_is_pinned() -> None:
    pinned = re.compile(r"[^:]+:(\d+\.\d+\.\d+)([-.\w]*)$")
    images = {f"prod:{name}": service["image"] for name, service in _services().items()}
    for kind in ("dev", "demo"):
        file = "docker-compose.yml" if kind == "dev" else f"docker-compose.{kind}.yml"
        images |= {
            f"{kind}:{name}": service["image"]
            for name, service in _compose(file)["services"].items()
            if "image" in service
        }
    for path in _dockerfiles():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(("FROM ", "COPY --from=")) and ("/" in line or ":" in line):
                image = line.split()[1].removeprefix("--from=")
                if ":" in image:  # FROM <stage> or COPY --from=<stage> name a stage
                    images[f"{path.relative_to(ROOT)}:{image}"] = image
    images |= _test_images()

    for where, image in images.items():
        assert "${PAROLES_VERSION:?}" in image or pinned.match(image), f"{where}: {image}"
    database = _services()["db"]["image"]
    assert _compose("docker-compose.yml")["services"]["db"]["image"] == database
    assert _compose("docker-compose.demo.yml")["services"]["db"]["image"] == database
    assert {image for image in _test_images().values() if "pgvector" in image} == {database}


# docs/legal/retention.md: the logs of the application are kept 90 days. Docker's own drivers
# bound their size, not their age: journald does, by the drop-in installed on the server.
def test_the_logs_are_kept_90_days_at_most() -> None:
    journald = (ROOT / "deploy" / "journald.conf").read_text(encoding="utf-8")

    for name, service in _services().items():
        assert service["logging"]["driver"] == "${LOG_DRIVER:-journald}", name
    assert "[Journal]" in journald
    for setting in ("MaxRetentionSec=89day", "MaxFileSec=1day", "Storage=persistent"):
        assert re.search(rf"^{setting}$", journald, re.M), setting


def test_the_database_has_no_way_out() -> None:
    compose = _compose()

    assert compose["services"]["db"]["networks"] == ["data"]
    assert compose["networks"]["data"]["internal"] is True
    assert "ports" not in compose["services"]["db"]


# An 8 GB server: the API holds the embedding model and, since S32, the NLI model, both in float32
# (3.6 GiB after a search); what is left goes to the system and to the build of the site during a
# deploy (docs/ops/deploy.md).
def test_every_service_has_a_memory_limit() -> None:
    services = _services()

    for name, service in services.items():
        assert _bytes(service["mem_limit"]) > 0, name
    assert sum(_bytes(services[name]["mem_limit"]) for name in LONG_RUNNING) <= 7 * GIB


def _template() -> dict[str, str]:
    lines = (ROOT / "deploy" / "env.example").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line and not line.startswith("#")]
    return dict(pairs)


def test_the_production_settings_are_all_listed() -> None:
    text = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    template = _template()
    used = set(re.findall(r"\$\{(\w+)", text))
    required = set(re.findall(r"\$\{(\w+)(?::\?|\})", text))

    assert required <= set(template), sorted(required - set(template))
    assert set(template) <= used, sorted(set(template) - used)
    # A misspelt name would be ignored without a word; PAROLES_VERSION is the release that runs.
    fields = {f"PAROLES_{name.upper()}" for name in Settings.model_fields} | {"PAROLES_VERSION"}
    assert {key for key in template if key.startswith("PAROLES_")} <= fields
    # What the production check asks for and the server alone can give.
    for key in (
        "PAROLES_FINGERPRINT_SALT",
        "PAROLES_PII_KEY",
        "PAROLES_SMTP_HOST",
        "PAROLES_MAIL_FROM",
        "PAROLES_ALERT_EMAIL",
        "PAROLES_AUTH_SECRET",
        "POSTGRES_APP_PASSWORD",
    ):
        assert key in template, key
    assert "PAROLES_DATABASE_URL" not in template


# S15 follow-up: `make up-full` gave the API neither the key of the notices nor the mail.
def test_the_full_profile_passes_the_notice_and_mail_settings() -> None:
    backend = _compose("docker-compose.yml")["services"]["api"]["environment"]

    for key in (
        "PAROLES_PII_KEY",
        "PAROLES_MAIL_BACKEND",
        "PAROLES_SMTP_HOST",
        "PAROLES_MAIL_FROM",
        "PAROLES_PUBLIC_SITE_URL",
        "PAROLES_AUTH_SECRET",
    ):
        assert backend[key] == f"${{{key}:-}}", key


# S25: the moderation of the API reads the registry of publishers and the copies the worker
# kept; it writes neither.
def test_the_full_profile_api_reads_the_registry_and_the_workers_copies() -> None:
    services = _compose("docker-compose.yml")["services"]

    assert services["api"]["volumes"] == [
        "./data/registry:/data/registry:ro",
        "snapshots:/data/snapshots:ro",
    ]
    assert "snapshots:/data/snapshots" in services["worker"]["volumes"]


# A dump of the database, plain or encrypted, never enters git (the repository is public), and
# no image is built from the root of the repository, where .env and data/ live.
# A public document the site renders when it is built must be in the image that builds it (the
# rules of the contributions, S24, were not: the build of the web image failed, seen in CI on
# 2026-12-20, as this workflow does not run when only the site's code changes).
def test_every_document_the_site_reads_at_build_is_copied_into_its_image() -> None:
    read = set()
    for source in (ROOT / "frontend" / "src").rglob("*.ts*"):
        for parts in re.findall(
            r'path\.join\(process\.cwd\(\), "\.\.", "docs", ([^)]*)\)', source.read_text()
        ):
            read.add("/".join(re.findall(r'"([^"]+)"', parts)))
    dockerfile = (ROOT / "frontend" / "Dockerfile").read_text()
    copied = re.findall(r"^COPY --from=docs (\S+) /docs/\1$", dockerfile, flags=re.MULTILINE)

    assert read, "no document read from docs/ was found: the pattern is out of date"
    missing = {
        document
        for document in read
        if not any(document == each or document.startswith(f"{each}/") for each in copied)
    }
    assert not missing, f"read at build but not copied by frontend/Dockerfile: {sorted(missing)}"


def test_no_dump_or_secret_reaches_git_or_an_image() -> None:
    for path in ("data/demo/paroles-demo.dump", "paroles-20261210T021500Z.dump.age", "x.dump"):
        ignored = subprocess.run(  # noqa: S603 (fixed arguments)
            ["git", "check-ignore", "--quiet", path],  # noqa: S607 (git on PATH)
            cwd=ROOT,
            check=False,
        )
        assert ignored.returncode == 0, path
    for compose in ("docker-compose.yml", "docker-compose.prod.yml"):
        for name, service in _compose(compose)["services"].items():
            build = service.get("build")
            if build is not None:
                context = build if isinstance(build, str) else build["context"]
                assert context.strip("./") != "", f"{compose}:{name}"


@pytest.mark.parametrize("name", ["db", "migrate", "api", "web", "caddy", "ops", "backup"])
def test_every_service_of_the_server_is_described(name: str) -> None:
    assert name in _services()
