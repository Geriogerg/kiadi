# SPDX-License-Identifier: AGPL-3.0-or-later
"""Embedding adapters without their models (roadmap S07): what CI checks without torch."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from paroles.adapters.ml.bge_m3_embedder import bge_m3_embedder
from paroles.adapters.ml.embedders import load_embedder
from paroles.adapters.ml.qwen3_embedder import qwen3_embedder
from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

PROMPTS = Path(__file__).resolve().parents[2] / "src/paroles/adapters/ml/prompts"
QWEN3 = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
BGE_M3 = "9a0624b896d81da7492a910ffa53731274b6cf3d"
DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


def settings(**values: object) -> Settings:
    return Settings(_env_file=None, database_url=DB_URL, **values)  # type: ignore[arg-type]


# T8
def test_qwen3_query_carries_the_versioned_instruction() -> None:
    prompt = PROMPTS / "qwen3_embedding_query_v1.md"
    instruction = prompt.read_text(encoding="utf-8").strip()

    embedder = qwen3_embedder(revision=QWEN3, device="cpu", max_tokens=512)

    assert "\n" not in instruction  # one sentence, in English (model card)
    assert embedder.query_text("L'âge de la retraite") == (
        f"Instruct: {instruction}\nQuery:L'âge de la retraite"
    )
    digest = hashlib.sha256(prompt.read_bytes()).hexdigest()[:8]
    assert embedder.query_prompt_version == f"qwen3_embedding_query_v1@{digest}"
    # Documents get no instruction; BGE-M3 needs none at all.
    bge = bge_m3_embedder(revision=BGE_M3, device="cpu", max_tokens=512)
    assert (bge.query_text("L'âge"), bge.query_prompt_version) == ("L'âge", None)


# T9
def test_model_id_names_the_repository_and_the_pinned_revision() -> None:
    script = (
        "import sys\n"
        "from paroles.adapters.ml.bge_m3_embedder import bge_m3_embedder\n"
        "from paroles.adapters.ml.qwen3_embedder import qwen3_embedder\n"
        f"q = qwen3_embedder(revision={QWEN3!r}, device='cpu', max_tokens=512)\n"
        f"b = bge_m3_embedder(revision={BGE_M3!r}, device='cpu', max_tokens=512)\n"
        "print(q.model_id, q.dimensions, b.model_id, b.dimensions, 'torch' in sys.modules)\n"
    )

    result = subprocess.run(  # noqa: S603 (this interpreter, a constant script)
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )

    assert result.stdout.split() == [
        f"Qwen/Qwen3-Embedding-0.6B@{QWEN3}",
        "1024",
        f"BAAI/bge-m3@{BGE_M3}",
        "1024",
        "False",  # building an embedder neither loads its model nor imports torch
    ]


# T10
def test_an_unknown_embedder_name_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="unknown embedder 'word2vec'"):
        load_embedder(settings(), name="word2vec")


def test_the_same_embedder_is_built_once_per_process() -> None:
    first = load_embedder(settings(), name="bge-m3")

    assert load_embedder(settings(), name="bge-m3") is first
    assert load_embedder(settings(), name="qwen3-embedding-0.6b") is not first
    assert load_embedder(settings(), name="bge-m3", device="mps") is not first
    assert first.model_id == f"BAAI/bge-m3@{BGE_M3}"
