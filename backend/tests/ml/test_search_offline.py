# SPDX-License-Identifier: AGPL-3.0-or-later
"""Acceptance criterion of S32: run as the API is run, the models of a search send nothing out of
the machine (ADR-0030).

transformers asks the Hugging Face Hub for the files of a model each time it loads one, even at
a pinned commit found in the cache, and remembers the answers for the rest of the process. So the
models are loaded in a fresh interpreter, with every connection out of the machine refused from
its start, and HF_HUB_OFFLINE=1 as `make api` and the image set it. The weights must be in the
cache (`make models`).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.ml

BACKEND = Path(__file__).resolve().parents[2]
# Refuses any connection but to the loopback, records it, then loads the query embedder and the
# NLI model of the default settings and runs each once. Synthetic French, fictional speaker.
PROBE = """
import asyncio, json, socket
seen = []
lookup, connect = socket.getaddrinfo, socket.socket.connect
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
def refused_lookup(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else str(host)
    if host is not None and name not in LOOPBACK:
        seen.append(name)
        raise OSError("no way out of this machine")
    return lookup(host, *args, **kwargs)
def refused_connect(self, address):
    if isinstance(address, tuple) and address[0] not in LOOPBACK:
        seen.append(str(address[0]))
        raise OSError("no way out of this machine")
    return connect(self, address)
socket.getaddrinfo = refused_lookup
socket.socket.connect = refused_connect

from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.nli_stance import NliStanceClassifier
from paroles.domain.stance import StanceInput
from paroles.settings import Settings

settings = Settings(_env_file=None)
vector = load_embedder(settings).embed_query("L'orateur veut fermer la piscine municipale.")
nli = NliStanceClassifier(revision=settings.nli_revision)
outcome = asyncio.run(nli.classify(
    "L'orateur veut fermer la piscine municipale.",
    StanceInput(text="Je veux fermer la piscine municipale à la fin de l'été."),
))
print(json.dumps({"seen": seen, "dims": len(vector), "label": outcome.result.label.value}))
"""


def probe(**env: str) -> dict[str, object]:
    """The probe in a fresh interpreter, with ``env`` over this process's environment."""
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("HF_HUB_")
    } | env
    result = subprocess.run(  # noqa: S603 (our own interpreter and code)
        [sys.executable, "-c", PROBE],
        capture_output=True,
        text=True,
        check=True,
        cwd=BACKEND,
        env=environment,
        timeout=600,
    )
    found: dict[str, object] = json.loads(result.stdout.strip().splitlines()[-1])
    return found


# S32-M1
def test_run_as_the_api_is_the_models_of_a_search_make_no_outbound_connection() -> None:
    found = probe(HF_HUB_OFFLINE="1")

    assert found == {"seen": [], "dims": 1024, "label": "supports"}
