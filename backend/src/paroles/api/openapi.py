# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OpenAPI document of the API: the contract the TypeScript client is generated from
(roadmap R05, ``make gen-api``).

FastAPI writes the document from the routes; it cannot see the body of an error, which the
error handlers build, nor the events of a stream, sent as ``ServerSentEvent``. ``ContractApp``
adds those models, under the names the routes refer to.

A stream declares its events in ``itemSchema`` (OpenAPI 3.2, which FastAPI already writes): one
named union, each event with its name and its data read as JSON. openapi-typescript does not read
``itemSchema``; the client types its events with the union, ``components["schemas"][...]``.
"""

from enum import StrEnum
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, TypeAdapter

from paroles.api import claims
from paroles.api.errors import Problem
from paroles.domain.entry_format import EntryErrorCode
from paroles.domain.errors import PersonRefusal, ProposalRefusal

REF_TEMPLATE = "#/components/schemas/{model}"


def add_schemas(schemas: dict[str, Any], *models: type[BaseModel]) -> None:
    """Add each model and the models it holds to ``schemas``.

    Raises:
        ValueError: a name already stands for another schema: the client would get one type
            for two shapes.
    """
    for model in models:
        schema = model.model_json_schema(ref_template=REF_TEMPLATE, mode="serialization")
        for name, definition in {**schema.pop("$defs", {}), model.__name__: schema}.items():
            if schemas.setdefault(name, definition) != definition:
                raise ValueError(f"two schemas named {name} in the OpenAPI document")


def add_enums(schemas: dict[str, Any], *enums: type[StrEnum]) -> None:
    """Add each closed list, under its name: no route returns it as a value, but a client reads
    it in a field typed as a string (the ``type`` of a refused field, roadmap S24)."""
    for enum in enums:
        if schemas.setdefault(enum.__name__, TypeAdapter(enum).json_schema()) != (
            TypeAdapter(enum).json_schema()
        ):
            raise ValueError(f"two schemas named {enum.__name__} in the OpenAPI document")


# The closed lists a client reads in a field the routes type as a string: why a proposal is
# refused, or a proposed person cannot be accepted (S25), or a line of a file of entries is
# (S37), in the ``type`` of the issue of its field.
CLOSED_LISTS: tuple[type[StrEnum], ...] = (ProposalRefusal, PersonRefusal, EntryErrorCode)

# The events of each stream, by path.
STREAMS: dict[str, type[BaseModel]] = {
    claims.router.prefix + claims.STREAM_PATH: claims.ClaimStreamEvent,
}


class ContractApp(FastAPI):
    """FastAPI, whose OpenAPI document also declares the body of every error and the events of
    every stream."""

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        document = super().openapi()  # kept by FastAPI as ``openapi_schema``: changed in place
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        add_schemas(schemas, Problem, *STREAMS.values())
        add_enums(schemas, *CLOSED_LISTS)
        for path, events in STREAMS.items():
            content = document["paths"][path]["get"]["responses"]["200"]["content"]
            content["text/event-stream"]["itemSchema"] = {
                "$ref": REF_TEMPLATE.format(model=events.__name__)
            }
        return document
