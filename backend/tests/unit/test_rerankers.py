# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reranker adapters without their models (roadmap S09): what CI checks without torch."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from paroles.adapters.ml.qwen3_reranker import PREFIX, SUFFIX, qwen3_reranker
from paroles.adapters.ml.rerankers import load_reranker
from paroles.domain.errors import ConfigurationError
from paroles.settings import Settings

PROMPTS = Path(__file__).resolve().parents[2] / "src/paroles/adapters/ml/prompts"
BGE = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
QWEN3 = "e61197ed45024b0ed8a2d74b80b4d909f1255473"
DB_URL = "postgresql+psycopg://user:not-a-real-password@localhost:5432/paroles_test"


def settings(**values: object) -> Settings:
    return Settings(_env_file=None, database_url=DB_URL, **values)  # type: ignore[arg-type]  # values are checked by pydantic


# T20
def test_load_reranker_builds_once_refuses_unknown_and_none_gives_none() -> None:
    first = load_reranker(settings(), name="bge-reranker-v2-m3")

    assert load_reranker(settings(), name="bge-reranker-v2-m3") is first
    assert load_reranker(settings(), name="bge-reranker-v2-m3", device="mps") is not first
    assert load_reranker(settings(), name="qwen3-reranker-0.6b") is not first
    assert first.model_id == f"BAAI/bge-reranker-v2-m3@{BGE}"
    assert first.prompt_version is None
    assert load_reranker(settings()) is None  # the default: no reranker
    assert load_reranker(settings(), name="none") is None
    with pytest.raises(ConfigurationError, match="unknown reranker 'colbert'"):
        load_reranker(settings(), name="colbert")


def test_building_a_reranker_neither_loads_its_model_nor_imports_torch() -> None:
    code = (
        "import sys\n"
        "from paroles.adapters.ml.rerankers import load_reranker\n"
        "from paroles.settings import Settings\n"
        f"s = Settings(_env_file=None, database_url={DB_URL!r})\n"
        "for name in ('bge-reranker-v2-m3', 'qwen3-reranker-0.6b'):\n"
        "    print(load_reranker(s, name=name).model_id)\n"
        "print('torch' in sys.modules)\n"
    )
    result = subprocess.run(  # noqa: S603 (our own interpreter and code)
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.split() == [
        f"BAAI/bge-reranker-v2-m3@{BGE}",
        f"Qwen/Qwen3-Reranker-0.6B@{QWEN3}",
        "False",
    ]


# T21
def test_qwen3_reranker_formats_pairs_like_the_model_card_and_versions_its_instruction() -> None:
    prompt = PROMPTS / "qwen3_reranker_instruction_v1.md"
    instruction = prompt.read_text(encoding="utf-8").strip()
    digest = hashlib.sha256(prompt.read_bytes()).hexdigest()[:8]

    reranker = qwen3_reranker(revision=QWEN3, device="cpu", max_tokens=512)

    assert reranker.model_id == f"Qwen/Qwen3-Reranker-0.6B@{QWEN3}"
    assert reranker.prompt_version == f"qwen3_reranker_instruction_v1@{digest}"
    assert reranker.pair_text("Q ?", "Un passage.") == (
        f"<Instruct>: {instruction}\n<Query>: Q ?\n<Document>: Un passage."
    )
    assert PREFIX == (
        "<|im_start|>system\nJudge whether the Document meets the requirements based on the "
        'Query and the Instruct provided. Note that the answer can only be "yes" or "no".'
        "<|im_end|>\n<|im_start|>user\n"
    )
    assert SUFFIX == "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    assert "\n" not in instruction
