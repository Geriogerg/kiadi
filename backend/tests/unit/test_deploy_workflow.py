# SPDX-License-Identifier: AGPL-3.0-or-later
"""``.github/workflows/deploy.yml``: a release tag deploys the staging (roadmap S17).

Read as data: a run needs GitHub, a registry and the server. The server side is tested in
``test_remote_deploy.py``, the image in ``tests/stack``.
"""

import re
from typing import Any

import yaml
from tests.stack.conftest import API_IMAGE
from tests.unit.test_deploy_files import ROOT
from tests.unit.test_tooling import _systemd_unit

WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict[Any, Any]:
    loaded: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return loaded


def _runs(job: dict[str, Any]) -> list[str]:
    return [step.get("run", "") for step in job["steps"]]


def _index(runs: list[str], fragment: str) -> int:
    [index] = [n for n, run in enumerate(runs) if fragment in run]
    return index


# The tests of ci.yml, then those of the production stack: the API image they ran is the one
# pushed, never built again. The job that writes packages never reaches the server; the job
# that reaches the server only reads them.
def test_a_version_tag_deploys_only_after_the_checks() -> None:
    deploy = _workflow("deploy.yml")
    jobs = deploy["jobs"]
    image, server = jobs["image"], jobs["deploy"]

    assert deploy[True] == {"push": {"tags": ["v*"]}}  # PyYAML reads the key `on` as True
    assert deploy["permissions"] == {}
    assert jobs["checks"]["uses"] == "./.github/workflows/ci.yml"
    assert "workflow_call" in _workflow("ci.yml")[True]
    assert (image["needs"], server["needs"]) == ("checks", "image")
    assert image["permissions"] == {"contents": "read", "packages": "write"}
    assert server["permissions"] == {"packages": "read"}
    assert server["environment"] == "staging"
    runs = _runs(image)
    assert _index(runs, "pytest -m stack") < _index(runs, "docker push")
    assert f'docker tag {API_IMAGE} "ghcr.io/geriogerg/paroles-api:$TAG"' in "\n".join(runs)
    assert "docker build" not in "\n".join(runs)
    api = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text("utf-8"))["services"]["api"]
    assert api["image"] == "ghcr.io/geriogerg/paroles-api:${PAROLES_VERSION:?}"


# A tag runs the checks once, in the deploy; a push to a branch runs them as before.
def test_the_checks_run_on_branches_and_the_deploy_on_tags() -> None:
    for name in ("ci.yml", "stack.yml"):
        assert _workflow(name)[True]["push"].get("branches") == ["**"], name


def test_the_deploy_checks_the_host_key_and_uses_no_third_party_ssh_action() -> None:
    server = _workflow("deploy.yml")["jobs"]["deploy"]
    run = "\n".join(_runs(server))
    env = {key: value for step in server["steps"] for key, value in step.get("env", {}).items()}

    assert not [step["uses"] for step in server["steps"] if "uses" in step]
    assert env["KNOWN_HOSTS"] == "${{ secrets.DEPLOY_KNOWN_HOSTS }}"
    assert "StrictHostKeyChecking=yes" in run
    assert "StrictHostKeyChecking=no" not in run
    assert "ssh-keyscan" not in run
    # The values of the run come through env, never written into the script (an injection).
    assert "${{" not in run
    # The token goes on the standard input of the server's forced command, never on a line.
    [ssh] = [line for line in run.splitlines() if "ssh " in line]
    assert ssh.startswith("printf '%s\\n' \"$TOKEN\" | ssh ")
    assert ssh.endswith('"deploy $TAG $ACTOR"')


# One account on the server runs everything: the deploy rewrites the clone and its .env, the
# daily job reads them (docs/ops/deploy.md). Its key may only run the deploy (authorized_keys).
def test_the_deploy_logs_in_as_the_account_of_the_daily_job() -> None:
    [run] = _runs(_workflow("deploy.yml")["jobs"]["deploy"])
    [user] = re.findall(r'"(\w+)@\$HOST"', run)

    assert user == _systemd_unit("paroles-daily.service")["Service"]["User"]
