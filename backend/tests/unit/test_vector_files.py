# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of texts to embed and of their vectors (roadmap S07, docs/ops/gpu-batch.md)."""

import base64
import json
import math
import struct
from uuid import UUID

import pytest

from paroles.adapters.vector_files import read_texts, read_vectors, text_line, vector_line
from paroles.domain.errors import VectorFileError
from paroles.domain.ids import PassageId

PASSAGE = PassageId(UUID("01936b2e-0000-7000-8000-000000000001"))
OTHER = PassageId(UUID("01936b2e-0000-7000-8000-000000000002"))
MODEL = "test/model@1"


def half(vector: list[float]) -> list[float]:
    """The values float16 keeps."""
    return list(struct.unpack(f"<{len(vector)}e", struct.pack(f"<{len(vector)}e", *vector)))


# T42
def test_a_vector_line_round_trips_at_half_precision() -> None:
    vector = [math.sin(i) / 32 for i in range(1024)]

    line = vector_line(PASSAGE, MODEL, vector)
    [read] = read_vectors([line], dimensions=1024)

    assert (read.passage_id, read.model_id) == (PASSAGE, MODEL)
    assert read.vector == half(vector)
    assert json.loads(line).keys() == {"passage_id", "model_id", "embedding"}
    assert line.endswith("\n")
    assert len(line) < 2900  # 2 bytes a value, in base64


def test_a_text_line_round_trips() -> None:
    text = "« L'âge de départ »,\nà 64 ans."

    assert list(read_texts([text_line(PASSAGE, text), text_line(OTHER, "Autre.")])) == [
        (PASSAGE, text),
        (OTHER, "Autre."),
    ]


def encoded(*values: float) -> str:
    return base64.b64encode(struct.pack(f"<{len(values)}e", *values)).decode()


def line(**fields: object) -> str:
    values: dict[str, object] = {
        "passage_id": str(OTHER),
        "model_id": MODEL,
        "embedding": encoded(0.6, 0.8),
    }
    return json.dumps({key: value for key, value in (values | fields).items() if value is not None})


# T43
@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ("{not json", "not a JSON object"),
        ('["a list"]', "not a JSON object"),
        (line(embedding="@@not base64@@"), "embedding is not base64"),
        (line(embedding=encoded(0.6, 0.8, 0.0)), "3 dimensions, not 2"),
        (line(embedding=encoded(0.6)[:-2]), "embedding is not base64"),
        (line(embedding=encoded(math.nan, 0.8)), "not finite"),
        (line(embedding=None), "missing embedding"),
        (line(passage_id="not-a-uuid"), "passage_id is not a UUID"),
        (line(model_id=""), "model_id is empty"),
        (line(model_id="test/other@2"), "test/other@2, but line 1 has test/model@1"),
    ],
)
def test_a_malformed_vector_line_is_refused_with_its_line_number(bad: str, reason: str) -> None:
    good = vector_line(PASSAGE, MODEL, [0.6, 0.8])

    with pytest.raises(VectorFileError, match=rf"^line 2: .*{reason}"):
        list(read_vectors([good, bad], dimensions=2))


def test_a_malformed_text_line_is_refused_with_its_line_number() -> None:
    with pytest.raises(VectorFileError, match=r"^line 2: missing text"):
        list(read_texts([text_line(PASSAGE, "Texte."), json.dumps({"passage_id": str(OTHER)})]))
