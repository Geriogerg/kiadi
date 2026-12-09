# SPDX-License-Identifier: AGPL-3.0-or-later
"""The method in use: what the methodology page shows next to its text (roadmap S13).

The method is the one a search started now would be stored with (``MethodVersion``): models,
prompt versions and thresholds, and its digest, the value of ``X-Method-Version``. Published
measures are not served yet: none exists before the evaluation set is annotated (ADR-0024).
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from paroles.api.deps import get_method_in_use
from paroles.domain.claims import MethodVersion

router = APIRouter(prefix="/v1", tags=["methodology"])


class LlmSystemOut(BaseModel):
    engine: str
    engine_version: str
    prompt_version: str


class MethodOut(BaseModel):
    retrieval: str
    embedder: str
    reranker: str | None
    passages: int  # how many passages a search examines
    stance: LlmSystemOut | None  # None: no classifier, passages stay unclassified
    min_confidence: float | None  # under it, a label is shown as nuanced
    conclusion: str
    conclusion_minimum: int  # passages for or against needed for a conclusion
    min_statement_words: int
    summary: LlmSystemOut | None  # None: no summary is written


class MethodologyOut(BaseModel):
    method_version: str | None
    method: MethodOut | None  # None: this server runs no claim search


@router.get("/methodology")
async def get_methodology(
    method: Annotated[MethodVersion | None, Depends(get_method_in_use)],
) -> MethodologyOut:
    """The search method in use on this server, and its version."""
    if method is None:
        return MethodologyOut(method_version=None, method=None)
    return MethodologyOut(
        method_version=method.digest, method=MethodOut.model_validate(method.as_dict())
    )
