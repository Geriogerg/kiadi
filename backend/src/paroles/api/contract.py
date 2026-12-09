# SPDX-License-Identifier: AGPL-3.0-or-later
"""Export the OpenAPI document (roadmap R05): ``python -m paroles.api.contract FILE``.

``make gen-api`` writes it to ``docs/schemas/openapi.json``, then generates the TypeScript
client from that file. A test keeps the file equal to what the code declares.
"""

import json
import sys
from pathlib import Path
from typing import Any

from paroles.api.app import create_app
from paroles.settings import Settings

# The document does not depend on the settings: these only let the app be built. Nothing
# connects (the engine is lazy), and no .env file is read.
_UNUSED = "postgresql+psycopg://unused:unused@127.0.0.1:1/unused"
_UNUSED_APP = "postgresql+psycopg://paroles_app:unused@127.0.0.1:1/unused"


def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of the API."""
    settings = Settings(_env_file=None, database_url=_UNUSED, app_database_url=_UNUSED_APP)
    return create_app(settings).openapi()


def write_openapi(path: Path) -> None:
    """Write the document as indented UTF-8 JSON, the form committed in the repository."""
    text = json.dumps(openapi_document(), indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_openapi(Path(sys.argv[1]))
