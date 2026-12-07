# SPDX-License-Identifier: AGPL-3.0-or-later
"""`paroles index embed-file`: embed a file of texts on any machine, without the database (S07)."""

import struct
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paroles.adapters.vector_files import read_texts, read_vectors, text_line, vector_line
from paroles.cli import index
from paroles.cli.main import app as cli
from paroles.domain.ids import PassageId, uuid7

DB_URL = "postgresql+psycopg://user:not-a-real-password@127.0.0.1:5432/paroles_test"


def half(vector: list[float]) -> list[float]:
    return list(struct.unpack(f"<{len(vector)}e", struct.pack(f"<{len(vector)}e", *vector)))


@pytest.fixture
def use_embedder(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Make the commands load ``embedder`` instead of a real model."""
    monkeypatch.setenv("PAROLES_DATABASE_URL", DB_URL)

    def use(embedder: Any) -> None:
        monkeypatch.setattr(index, "load_embedder", lambda *_, **__: embedder)

    return use


# T44
def test_embedding_a_file_skips_the_passages_already_written(
    tmp_path: Path, hashing_embedder: Any, use_embedder: Any
) -> None:
    embedder = hashing_embedder()
    use_embedder(embedder)
    texts = tmp_path / "texts.jsonl"
    texts.write_text(
        "".join(
            text_line(PassageId(uuid7()), f"Le passage {n} parle de la retraite.") for n in range(5)
        ),
        encoding="utf-8",
    )
    passages = list(read_texts(texts.read_text(encoding="utf-8").splitlines()))
    out = tmp_path / "vectors.jsonl"
    # A first run stopped after two passages.
    out.write_text(
        "".join(
            vector_line(passage_id, embedder.model_id, embedder.embed_query(text))
            for passage_id, text in passages[:2]
        ),
        encoding="utf-8",
    )
    embedder.batches = 0

    args = ["index", "embed-file", str(texts), "--out", str(out), "--batch", "2"]
    result = CliRunner().invoke(cli, args)

    assert result.exit_code == 0, result.output
    assert f"3 passages embedded, 2 already in {out}" in result.output
    assert embedder.batches == 2  # the three left, two at a time
    written = list(read_vectors(out.read_text(encoding="utf-8").splitlines(), dimensions=1024))
    assert [line.passage_id for line in written] == [passage_id for passage_id, _ in passages]
    assert {line.model_id for line in written} == {embedder.model_id}
    assert written[4].vector == half(embedder.embed_query(passages[4][1]))

    again = CliRunner().invoke(cli, args)
    assert "0 passages embedded, 5 already in" in again.output


def test_a_file_of_vectors_is_never_appended_by_another_model(
    tmp_path: Path, hashing_embedder: Any, use_embedder: Any
) -> None:
    texts, out = tmp_path / "texts.jsonl", tmp_path / "vectors.jsonl"
    texts.write_text(text_line(PassageId(uuid7()), "Le texte."), encoding="utf-8")
    use_embedder(hashing_embedder("test/a@1"))
    assert (
        CliRunner().invoke(cli, ["index", "embed-file", str(texts), "--out", str(out)]).exit_code
        == 0
    )
    use_embedder(hashing_embedder("test/b@1"))

    result = CliRunner().invoke(cli, ["index", "embed-file", str(texts), "--out", str(out)])

    assert result.exit_code == 1
    assert f"{out} holds vectors of test/a@1, not of test/b@1" in result.output
