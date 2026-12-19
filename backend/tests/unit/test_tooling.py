# SPDX-License-Identifier: AGPL-3.0-or-later
"""Repository tooling guards: Claude hooks, .env.example, .gitignore (roadmap R01)."""

import configparser
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from paroles.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
HOOKS = sorted((ROOT / ".claude" / "hooks").glob("*.sh"))
GIT = shutil.which("git")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    assert GIT is not None
    return subprocess.run(  # noqa: S603 (fixed arguments)
        [GIT, *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


@pytest.mark.skipif(GIT is None, reason="needs git")
def test_every_claude_hook_is_executable() -> None:
    assert HOOKS, "no hook script found"
    for hook in HOOKS:
        relative = hook.relative_to(ROOT).as_posix()
        mode = git("ls-files", "-s", "--", relative).stdout.split(" ", 1)[0]
        assert mode == "100755", f"{relative} has git mode {mode!r}"
        assert os.access(hook, os.X_OK), f"{relative} is not executable on disk"


def run_protect_hook(file_path: Path) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(file_path)}})
    return subprocess.run(  # noqa: S603 (the script under test, run as Claude Code runs it)
        [str(ROOT / ".claude" / "hooks" / "protect-files.sh")],
        input=payload,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("jq") is None, reason="the hooks need jq")
@pytest.mark.parametrize("name", [".env", ".env.local", "backend/.env"])
def test_protect_hook_blocks_secrets_files(name: str) -> None:
    result = run_protect_hook(ROOT / name)
    assert result.returncode == 2
    assert "Blocked" in result.stderr


@pytest.mark.skipif(shutil.which("jq") is None, reason="the hooks need jq")
def test_protect_hook_lets_env_example_through() -> None:
    assert run_protect_hook(ROOT / ".env.example").returncode == 0


_ASSIGNMENT = re.compile(r"^[A-Z_][A-Z0-9_]*=")
_LISTED_KEY = re.compile(r"^(?:#\s*)?(PAROLES_[A-Z0-9_]+)=")


def test_env_example_lists_every_setting_and_parses() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    malformed = [
        (number, line)
        for number, line in enumerate(lines, start=1)
        if line.strip() and not line.startswith("#") and not _ASSIGNMENT.match(line)
    ]
    assert not malformed, f"not KEY=VALUE nor a comment: {malformed}"

    # A setting is listed when it is set, or shown commented out with its default or a placeholder.
    listed = {m.group(1) for line in lines if (m := _LISTED_KEY.match(line))}
    expected = {f"PAROLES_{name.upper()}" for name in Settings.model_fields}
    assert sorted(expected - listed) == [], "settings missing from .env.example"
    assert sorted(listed - expected) == [], "unknown PAROLES_ keys in .env.example"


@pytest.mark.skipif(GIT is None, reason="needs git")
@pytest.mark.parametrize(
    "path",
    [
        "data/seed/x.jsonl",
        "backend/data/seed/x.jsonl",
        "backend/data/raw/x.zip",
        "backend/data/cache/x.json",
        "backend/data/annotation/x.json",
        # S21 (ADR-0034 point 9): the private copies of checked pages.
        "data/snapshots/kept/x.gz",
        "backend/data/snapshots/staging/x.gz",
    ],
)
def test_data_folders_are_ignored_from_backend_too(path: str) -> None:
    # Commands run from backend/ may write ../data/… or data/…: the corpus never reaches git.
    assert git("check-ignore", "-q", "--no-index", path).returncode == 0, path


def claude_permissions() -> dict[str, list[str]]:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    permissions: dict[str, list[str]] = settings["permissions"]
    return permissions


def test_claude_settings_deny_editing_secrets_files() -> None:
    deny = claude_permissions()["deny"]
    secrets = [rule[len("Read(") : -1] for rule in deny if rule.startswith("Read(./")]
    assert secrets, "no secrets file is denied"
    missing = [path for path in secrets if f"Edit({path})" not in deny]
    assert missing == [], "secrets files Claude may still edit"
    # The placeholders file is edited on purpose: no rule may catch it.
    assert not any(rule.startswith("Edit(./.env*") for rule in deny)


def test_claude_settings_narrow_docker_compose() -> None:
    compose = {rule for rule in claude_permissions()["allow"] if "docker compose" in rule}
    assert compose == {
        f"Bash(docker compose {sub}:*)" for sub in ("up", "ps", "logs", "exec", "config")
    }


def test_frontend_hooks_run_pnpm_from_the_frontend_folder() -> None:
    # From the repository root, corepack runs its own default pnpm, which refuses the version
    # pinned in frontend/package.json: a hook must start in frontend/, as make lint does.
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text("utf-8"))
    entries = [
        hook["entry"]
        for repo in config["repos"]
        for hook in repo["hooks"]
        if "pnpm" in hook.get("entry", "")
    ]

    assert len(entries) == 2
    for entry in entries:
        assert entry.startswith("sh -c 'cd frontend && pnpm "), entry


# R14: uvicorn's access log writes the client's address and the query string of every request.
def test_the_server_commands_disable_the_access_log() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    commands = {
        "make api": [line for line in makefile.splitlines() if "uvicorn " in line],
        "compose": [" ".join(compose["services"]["api"]["command"])],
        "Dockerfile": [line for line in dockerfile.splitlines() if line.startswith("CMD")],
    }

    for where, lines in commands.items():
        assert lines, where
        for line in lines:
            assert "--no-access-log" in line, where


# S14: the profile page is rendered by the Next server, which asks the API itself.
def test_the_web_server_is_told_where_it_reaches_the_api() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    playwright = (ROOT / "frontend" / "playwright.config.ts").read_text(encoding="utf-8")

    # Inside the compose network the API is the service "api", not the browser's localhost.
    assert compose["services"]["web"]["environment"]["API_INTERNAL_URL"] == "http://api:8000"
    assert "API_INTERNAL_URL: API_URL" in playwright


# S14: an exploration notebook, outside the application. It is committed without outputs
# (they would hold passages of the corpus), and nothing it needs becomes a dependency.
def test_the_bertopic_notebook_is_exploration_only() -> None:
    notebook = json.loads(
        (ROOT / "notebooks" / "bertopic_exploration.ipynb").read_text(encoding="utf-8")
    )
    code = [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]
    sources = [
        path.read_text(encoding="utf-8") for path in (ROOT / "backend" / "src").rglob("*.py")
    ]
    project = (ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")

    assert notebook["nbformat"] == 4
    assert code
    assert [cell["outputs"] for cell in code] == [[] for _ in code]
    assert {cell["execution_count"] for cell in code} == {None}
    assert not [source for source in sources if "bertopic" in source.lower()]
    assert "bertopic" not in project.lower()
    assert "jupyter" not in project.lower()


# The scripts of the server run as they are, from a clone of the repository (S17).
@pytest.mark.skipif(GIT is None, reason="needs git")
def test_every_script_of_the_server_is_executable() -> None:
    scripts = sorted((ROOT / "deploy").rglob("*.sh"))
    assert scripts, "no script in deploy/"
    for script in scripts:
        relative = script.relative_to(ROOT).as_posix()
        mode = git("ls-files", "-s", "--", relative).stdout.split(" ", 1)[0]
        assert mode == "100755", f"{relative} has git mode {mode!r}"
        assert script.read_text(encoding="utf-8").startswith("#!/bin/sh\n"), relative


def _systemd_unit(name: str) -> configparser.ConfigParser:
    unit = configparser.ConfigParser(interpolation=None, strict=False)
    unit.optionxform = str  # type: ignore[assignment, method-assign]  # systemd keys keep their case
    unit.read_string((ROOT / "deploy" / "systemd" / name).read_text(encoding="utf-8"))
    return unit


# S17: the purge, the acknowledgments, the backup and the budget alert run every day; a day
# missed while the server was off runs when it starts again.
def test_the_daily_job_runs_every_day_and_catches_up_after_a_stop() -> None:
    timer, service = _systemd_unit("paroles-daily.timer"), _systemd_unit("paroles-daily.service")

    assert re.fullmatch(r"\*-\*-\* \d\d:\d\d:00 UTC", timer["Timer"]["OnCalendar"])
    assert timer["Timer"]["Persistent"] == "true"
    assert timer["Timer"]["Unit"] == "paroles-daily.service"
    assert timer["Install"]["WantedBy"] == "timers.target"
    assert service["Service"]["Type"] == "oneshot"
    assert service["Service"]["ExecStart"].endswith("/deploy/daily.sh")
    assert service["Service"]["User"] not in {"root", "0"}


# S16-G1: a process that escapes its container is not root on the machine.
@pytest.mark.parametrize("folder", ["backend", "frontend", "deploy/backup"])
def test_every_image_runs_as_a_user_that_is_not_root(folder: str) -> None:
    lines = (ROOT / folder / "Dockerfile").read_text(encoding="utf-8").splitlines()
    final_stage = max(number for number, line in enumerate(lines) if line.startswith("FROM "))
    users = [line.split()[1] for line in lines[final_stage:] if line.startswith("USER ")]

    assert users, f"{folder}/Dockerfile: its final stage names no user, so it runs as root"
    assert users[-1].split(":")[0] not in {"root", "0"}, folder


# S16-G2: known vulnerabilities of both lock files are looked up at each push. The job does
# not block yet (docs/04-quality.md §4.6): it will before the site is public.
def test_the_ci_audits_both_lockfiles_without_blocking() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    job = workflow["jobs"]["audit"]
    commands = [step.get("run", "") for step in job["steps"]]
    assert job["continue-on-error"] is True
    for audit in ("uv audit --locked", "pnpm audit --prod"):
        assert any(audit in command for command in commands), audit
        assert audit in makefile, f"`make audit` runs the same: {audit}"
    assert "\naudit:" in makefile


# S17: the tests that build and run the Docker images take minutes and download the model
# weights. They run apart (make test-stack, .github/workflows/stack.yml), never in the fast suite,
# in make test-int, in the main CI job nor in the Stop hook, which must all agree.
def test_the_stack_tests_run_apart() -> None:
    project = (ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    hook = (ROOT / ".claude" / "hooks" / "stop-checks.sh").read_text(encoding="utf-8")
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    stack_file = ROOT / ".github" / "workflows" / "stack.yml"

    def expression(name: str) -> str:
        found = re.search(rf"^{name} := (.+)$", makefile, re.MULTILINE)
        assert found, name
        return found.group(1).strip()

    fast, every = expression("FAST_TESTS"), expression("CI_TESTS")
    assert '  "stack: ' in project
    assert fast.endswith(" and not stack")
    assert every.endswith(" and not stack")
    assert f"pytest -q -x -m '{fast}'" in hook
    backend = [step.get("run", "") for step in ci["jobs"]["backend"]["steps"]]
    assert any(f'pytest -m "{every}"' in command for command in backend)
    assert re.search(r"^test-stack:.*\n\tcd backend && uv run pytest -m stack", makefile, re.M)

    stack = yaml.safe_load(stack_file.read_text("utf-8"))
    triggers = stack[True]  # PyYAML reads the key `on` as the boolean True
    for path in ("deploy/**", "backend/Dockerfile", "frontend/Dockerfile"):
        assert path in triggers["push"]["paths"], path
    assert {"schedule", "workflow_call", "workflow_dispatch"} <= set(triggers)
    commands = [step.get("run", "") for job in stack["jobs"].values() for step in job["steps"]]
    assert any("pytest -m stack" in command for command in commands)


# S32: transformers asks the Hugging Face Hub for the files of a model each time it loads one,
# even at a pinned commit found in the cache. Like the image (backend/Dockerfile), the API run
# by `make api` reads only its cache, so that a search sends nothing out of the machine; `make
# models` downloads the weights the settings name, once (paroles index warm-up).
def test_make_api_runs_the_models_offline_and_make_models_downloads_them() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    def recipe(target: str) -> str:
        found = re.search(rf"^{target}:.*\n\t(.+)$", makefile, re.MULTILINE)
        assert found, target
        return found.group(1)

    assert "HF_HUB_OFFLINE=1" in recipe("api")
    assert "uvicorn paroles.asgi:create_app" in recipe("api")
    assert "paroles index warm-up" in recipe("models")
    assert "HF_HUB_OFFLINE" not in recipe("models")


# S21 (ADR-0034 point 16): the page fetcher, with its checks, is the only way to the network;
# trafilatura's own downloader would skip them. Whatever the form of the reference.
_DOWNLOADER = re.compile(
    r"\b(?:fetch_url|fetch_response)\b"
    r"|trafilatura\.downloads\b"
    r"|from\s+trafilatura\s+import\s[^\n]*\bdownloads\b"
    r"|[\"']trafilatura\.downloads[\"']"
)


def downloader_references(text: str) -> list[str]:
    return _DOWNLOADER.findall(text)


@pytest.mark.parametrize(
    "planted",
    [
        "from trafilatura import fetch_url",
        "page = trafilatura.downloads.fetch_response(url)",
        "import trafilatura.downloads",
        "from trafilatura import extract, downloads",
        "importlib.import_module('trafilatura.downloads')",
        "getattr(trafilatura, 'fetch_url')",
    ],
)
def test_the_downloader_guard_sees_any_reference(planted: str) -> None:
    assert downloader_references(planted)


def test_no_module_references_trafilaturas_downloader() -> None:
    found = {
        path.relative_to(ROOT).as_posix(): refs
        for path in (ROOT / "backend" / "src").rglob("*.py")
        if (refs := downloader_references(path.read_text(encoding="utf-8")))
    }

    assert found == {}


# S21 (ADR-0034 point 1): the worker that checks the contributions runs natively (`make worker`)
# or in its container (`make up-full`), with the registry of publishers it reads, read-only, and
# a volume for the private copies of pages, which nothing serves. S25 (ADR-0036): the API reads
# them, read-only, for a moderator to decide a held contribution; no other service mounts them.
def test_the_worker_checks_the_contributions_natively_and_in_its_container() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    found = re.search(r"^worker:.*## (.+)\n\t(.+)$", makefile, re.MULTILINE)
    worker = compose["services"]["worker"]

    assert found is not None
    assert found.group(2) == "cd backend && uv run paroles contributions work"
    assert "placeholder" not in found.group(1)
    assert worker["command"] == ["paroles", "contributions", "work"]
    assert "./data/registry:/data/registry:ro" in worker["volumes"]
    assert "snapshots:/data/snapshots" in worker["volumes"]
    assert "snapshots" in compose["volumes"]
    # The image's user writes the copies: the folder a new volume starts from is its own.
    assert "/data/snapshots" in dockerfile
    for name, service in compose["services"].items():
        mounted = [volume for volume in service.get("volumes", []) if "snapshots" in volume]
        if name != "worker":
            assert mounted == (["snapshots:/data/snapshots:ro"] if name == "api" else []), name


# S21 (ADR-0034 point 1): `docker compose stop worker` lets the contribution under way be decided
# (docs/ops/dev.md): Docker waits longer than its work outside the database lasts, with room for
# the decision, before it kills the worker.
def test_the_worker_container_is_given_the_time_to_finish_its_contribution() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    fields = Settings.model_fields
    work_s = float(fields["worker_work_timeout_s"].default) + float(
        fields["extraction_timeout_s"].default
    )

    grace = re.fullmatch(r"(\d+)s", compose["services"]["worker"].get("stop_grace_period", ""))

    assert grace is not None
    assert int(grace.group(1)) >= work_s + 10
