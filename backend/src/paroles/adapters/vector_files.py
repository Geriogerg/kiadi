# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files of texts to embed and of their vectors: JSON Lines (roadmap S07, ADR-0013).

They carry the embedding of public passages to a machine with a GPU and back
(``docs/ops/gpu-batch.md``)::

    {"passage_id": "<uuid>", "text": "<the passage>"}
    {"passage_id": "<uuid>", "model_id": "<repository>@<commit>", "embedding": "<base64>"}

An embedding is its values in float16, little-endian, in base64: the precision of ``halfvec``,
in about 2.7 kB a line. A file of vectors holds those of one model. Files are read line by line;
an error names its line.
"""

import base64
import binascii
import json
import math
import struct
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from paroles.domain.errors import VectorFileError
from paroles.domain.ids import PassageId


@dataclass(frozen=True, slots=True)
class VectorLine:
    passage_id: PassageId
    model_id: str
    vector: list[float]


def text_line(passage_id: PassageId, text: str) -> str:
    return json.dumps({"passage_id": str(passage_id), "text": text}, ensure_ascii=False) + "\n"


def vector_line(passage_id: PassageId, model_id: str, vector: Sequence[float]) -> str:
    packed = struct.pack(f"<{len(vector)}e", *vector)
    fields = {
        "passage_id": str(passage_id),
        "model_id": model_id,
        "embedding": base64.b64encode(packed).decode("ascii"),
    }
    return json.dumps(fields) + "\n"


def read_texts(lines: Iterable[str]) -> Iterator[tuple[PassageId, str]]:
    """(ID, text) of every line, in order.

    Raises:
        VectorFileError: At the first malformed line.
    """
    for number, line in enumerate(lines, start=1):
        fields = _object(line, number)
        text = fields.get("text")
        if not isinstance(text, str) or not text:
            raise VectorFileError(f"line {number}: missing text")
        yield _passage_id(fields, number), text


def read_vectors(lines: Iterable[str], *, dimensions: int) -> Iterator[VectorLine]:
    """The vectors of every line, in order, all of one model and of ``dimensions`` values.

    Raises:
        VectorFileError: At the first malformed line, or the first of another model.
    """
    first_model: str | None = None
    for number, line in enumerate(lines, start=1):
        fields = _object(line, number)
        passage_id = _passage_id(fields, number)
        model_id = fields.get("model_id")
        if not isinstance(model_id, str) or not model_id:
            raise VectorFileError(f"line {number}: model_id is empty or missing")
        if first_model is None:
            first_model = model_id
        elif model_id != first_model:
            raise VectorFileError(
                f"line {number}: vectors of {model_id}, but line 1 has {first_model}: "
                "a file holds the vectors of one model"
            )
        yield VectorLine(passage_id, model_id, _vector(fields, number, dimensions))


def _object(line: str, number: int) -> dict[str, Any]:
    try:
        fields = json.loads(line)
    except json.JSONDecodeError:
        fields = None
    if not isinstance(fields, dict):
        raise VectorFileError(f"line {number}: not a JSON object")
    return fields


def _passage_id(fields: dict[str, Any], number: int) -> PassageId:
    try:
        return PassageId(UUID(str(fields["passage_id"])))
    except (KeyError, ValueError):
        raise VectorFileError(f"line {number}: passage_id is not a UUID") from None


def _vector(fields: dict[str, Any], number: int, dimensions: int) -> list[float]:
    if "embedding" not in fields:
        raise VectorFileError(f"line {number}: missing embedding")
    try:
        packed = base64.b64decode(str(fields["embedding"]), validate=True)
    except binascii.Error:
        raise VectorFileError(f"line {number}: embedding is not base64") from None
    if len(packed) != 2 * dimensions:
        raise VectorFileError(
            f"line {number}: embedding has {len(packed) / 2:g} dimensions, not {dimensions}"
        )
    vector = list(struct.unpack(f"<{dimensions}e", packed))
    if not all(math.isfinite(value) for value in vector):
        raise VectorFileError(f"line {number}: embedding holds a value that is not finite")
    return vector
