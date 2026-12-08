# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OpenAPI document of the API: the contract the TypeScript client is generated from
(roadmap R05, ``make gen-api``).

FastAPI writes the document from the routes; it cannot see the body of an error, which the
error handlers build. ``ContractApp`` adds those models, under the names the routes refer to.
"""

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from paroles.api.errors import Problem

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


class ContractApp(FastAPI):
    """FastAPI, whose OpenAPI document also declares the body of every error."""

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        document = super().openapi()  # kept by FastAPI as ``openapi_schema``: changed in place
        add_schemas(document.setdefault("components", {}).setdefault("schemas", {}), Problem)
        return document
