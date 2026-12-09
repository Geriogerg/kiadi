# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /v1/methodology end to end (roadmap S13).

The fictional sitting of ``tests/fixtures/search``, its hashing embedder and scripted models:
no real person, no paid call.
"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from paroles.api.app import create_app
from paroles.api.deps import ClaimModels
from paroles.settings import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(migrated_url: str, app_url: str) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url=migrated_url,
        app_database_url=app_url,
        fingerprint_salt="not-a-real-salt",
    )


async def _client(settings: Settings, models: ClaimModels | None) -> AsyncIterator[Any]:
    app = create_app(settings, claims=models)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await app.state.engine.dispose()


async def test_methodology_gives_the_method_in_use(
    settings: Settings, sitting: Any, scripted_stance: Any, scripted_summary: Any
) -> None:
    models = ClaimModels(
        embedder=sitting.embedder, classifier=scripted_stance({}), writer=scripted_summary()
    )
    async for client in _client(settings, models):
        search = await client.post(
            "/v1/claims/search",
            json={
                "person_id": str(sitting.persons["A"].id),
                "hypothesis": "Il faut repousser l'âge de départ à la retraite",
            },
        )
        stored = (await client.get(f"/v1/claims/{search.json()['query_id']}")).json()
        response = await client.get("/v1/methodology")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "method_version": search.headers["x-method-version"],
        "method": stored["method"],
    }
    assert response.json()["method"]["stance"].keys() == {
        "engine",
        "engine_version",
        "prompt_version",
    }


async def test_methodology_without_search_models_says_so(settings: Settings) -> None:
    async for client in _client(settings, None):
        response = await client.get("/v1/methodology")

    assert response.status_code == 200, response.text
    assert response.json() == {"method_version": None, "method": None}
