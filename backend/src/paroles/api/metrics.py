# SPDX-License-Identifier: AGPL-3.0-or-later
"""``GET /metrics`` for a Prometheus scraper (roadmap S16, ADR-0028).

For the operator only: outside the API contract, and closed unless the server holds a token
(``PAROLES_METRICS_TOKEN``) that the scraper sends as a bearer token. Closed, it answers 404
like any address the API does not know. The reverse proxy does not route it either.
"""

import secrets
from http import HTTPStatus

from fastapi import APIRouter, HTTPException, Request, Response

router = APIRouter()
_BEARER = "Bearer "


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    token = request.app.state.settings.metrics_token
    sent = request.headers.get("Authorization", "")
    if (
        token is None
        or not sent.startswith(_BEARER)
        or not secrets.compare_digest(
            sent.removeprefix(_BEARER).encode(), token.get_secret_value().encode()
        )
    ):
        raise HTTPException(HTTPStatus.NOT_FOUND)
    found = request.app.state.metrics
    return Response(found.render(), media_type=found.content_type)
