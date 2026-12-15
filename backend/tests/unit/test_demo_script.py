# SPDX-License-Identifier: AGPL-3.0-or-later
"""``make demo`` (scripts/demo.sh, roadmap S17, docs/ops/demo.md).

The demo runs in its own compose project (docker-compose.demo.yml); a stub ``docker`` records
what the script asks of it and answers like the database of the demo. The real dump is tested
in ``tests/integration/test_backup_restore.py``.
"""

import hashlib
import os
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from tests.unit.test_deploy_files import ROOT

SCRIPT = ROOT / "scripts" / "demo.sh"
COMPOSE = "compose --file docker-compose.demo.yml --project-name paroles-demo"
DUMP = b"PGDMP a fictional dump"
LISTING = """;
; Archive created at 2026-12-15 12:00:00 UTC
4321; 0 16390 TABLE DATA public person paroles_app
4322; 0 16400 TABLE DATA public passage paroles_app
"""
STUB = """#!/bin/sh
printf '%s\\n' "$*" >>"$CALLS"
case "$*" in
*"pg_restore --list"*) cat >/dev/null; cat "$LISTING" ;;
*"FROM pg_tables"*) printf '%s\\n' "$DEMO_DB_TABLES" ;;
*pg_restore*) cat >"$CALLS.restored" ;;
esac
"""


@dataclass(frozen=True)
class Demo:
    folder: Path

    def run(
        self, *, tables: int = 0, listing: str = LISTING, **settings: str
    ) -> tuple[int, str, list[str]]:
        stubs = self.folder / "bin"
        stubs.mkdir(exist_ok=True)
        (stubs / "docker").write_text(STUB, encoding="utf-8")
        (stubs / "docker").chmod(0o755)
        (self.folder / "listing").write_text(listing, encoding="utf-8")
        calls = self.folder / "calls"
        calls.unlink(missing_ok=True)
        done = subprocess.run(  # noqa: S603 (the script under test)
            ["/bin/sh", str(SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
            # The system's tools only: the checksum is computed by sha256sum or shasum.
            env={
                "PATH": f"{stubs}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "HOME": str(self.folder),
                "CALLS": str(calls),
                "LISTING": str(self.folder / "listing"),
                "DEMO_DB_TABLES": str(tables),
                "DEMO_DIR": str(self.folder / "demo"),
                "DEMO_VERSION": "v0.1.0",
                **settings,
            },
        )
        lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return done.returncode, done.stderr, lines

    def restored(self) -> bytes | None:
        path = self.folder / "calls.restored"
        return path.read_bytes() if path.exists() else None


@pytest.fixture
def demo(tmp_path: Path) -> Demo:
    return Demo(tmp_path)


@pytest.fixture
def served(tmp_path: Path) -> Iterator[str]:
    """The dump, served over http from a folder: the address to download it from."""
    folder = tmp_path / "www"
    folder.mkdir()
    (folder / "paroles-demo.dump").write_bytes(DUMP)
    handler = partial(SimpleHTTPRequestHandler, directory=str(folder))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/paroles-demo.dump"
    finally:
        server.shutdown()
        server.server_close()


SHA256 = hashlib.sha256(DUMP).hexdigest()


def test_the_demo_refuses_a_dump_whose_checksum_or_manifest_differs(
    demo: Demo, served: str, tmp_path: Path
) -> None:
    local = tmp_path / "local.dump"
    local.write_bytes(DUMP)

    altered, altered_error, _ = demo.run(DEMO_DUMP=str(local), DEMO_SHA256="0" * 64)
    clients, clients_error, _ = demo.run(
        DEMO_DUMP=served,
        DEMO_SHA256=SHA256,
        listing=LISTING + "4323; 0 16410 TABLE DATA public claim_query paroles_app\n",
    )

    assert altered == 1
    assert SHA256 in altered_error
    assert clients == 1
    assert "claim_query" in clients_error
    assert (tmp_path / "demo" / "paroles-demo.dump").read_bytes() == DUMP  # downloaded
    assert demo.restored() is None


def test_the_demo_restores_once_and_starts_again_without_restoring(demo: Demo, served: str) -> None:
    first, first_error, first_calls = demo.run(DEMO_DUMP=served, DEMO_SHA256=SHA256)
    restored = demo.restored()
    again, again_error, again_calls = demo.run(tables=25)

    assert first == 0, first_error
    assert restored == DUMP
    assert [call for call in first_calls if "pg_restore" in call or " up " in call] == [
        f"{COMPOSE} up --detach --wait db",
        f"{COMPOSE} exec -T db pg_restore --list",
        f"{COMPOSE} exec -T db pg_restore --no-owner --single-transaction --exit-on-error"
        " --username paroles --dbname paroles",
        f"{COMPOSE} up --detach --wait --wait-timeout 600",
    ]
    assert again == 0, again_error
    assert [call for call in again_calls if "pg_restore" in call or " up " in call] == [
        f"{COMPOSE} up --detach --wait db",
        f"{COMPOSE} up --detach --wait --wait-timeout 600",
    ]


# A second clone, a second machine: the demo has its own project, its own volume, ports of its
# own, and no secret at all. Nothing in it reaches the database of development.
def test_the_demo_never_touches_the_development_database_and_holds_no_key() -> None:
    demo = yaml.safe_load((ROOT / "docker-compose.demo.yml").read_text(encoding="utf-8"))
    development = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    script = SCRIPT.read_text(encoding="utf-8")
    text = (ROOT / "docker-compose.demo.yml").read_text(encoding="utf-8")

    assert demo["name"] == "paroles-demo" != development["name"]
    assert "ports" not in demo["services"]["db"]
    published = [port for service in demo["services"].values() for port in service.get("ports", [])]
    assert published
    for port in published:
        assert port.startswith("127.0.0.1:${DEMO_"), port
    assert not [name for name, service in demo["services"].items() if "env_file" in service]
    for secret in ("KEY", "SECRET", "TOKEN", "${POSTGRES_PASSWORD", "SMTP", "DSN"):
        assert secret not in text, secret
    assert script.count("docker compose") == 1
    assert f"docker {COMPOSE}" in script
    assert "docker-compose.yml" not in script
    assert ".env" not in script
    assert "scripts/demo.sh" in (ROOT / "Makefile").read_text(encoding="utf-8")
