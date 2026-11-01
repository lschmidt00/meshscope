"""Export des OpenAPI-Schemas für den generierten TypeScript-Client des Frontends.

Aufruf: ``python -m fmo.openapi_export <ziel.json>`` (siehe scripts/gen-api-client.sh).
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from fmo.api.app import create_app
from fmo.core.config import Settings


def build_schema() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(data_dir=Path(tmp), credential_store="memory", log_file_enabled=False)
        app = create_app(settings, api_token=SecretStr("x" * 40))
        schema: dict[str, Any] = app.openapi()
        app.state.container.database.dispose()
    return schema


def render() -> str:
    return json.dumps(build_schema(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Aufruf: python -m fmo.openapi_export <ziel.json>", file=sys.stderr)
        return 2
    Path(args[0]).write_text(render(), encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
