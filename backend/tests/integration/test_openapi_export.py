from __future__ import annotations

from pathlib import Path

import pytest

from fmo import openapi_export

FRONTEND_SCHEMA = Path(__file__).resolve().parents[3] / "frontend" / "src" / "api" / "openapi.json"


@pytest.mark.skipif(not FRONTEND_SCHEMA.exists(), reason="Frontend nicht vorhanden")
def test_openapi_up_to_date() -> None:
    """Schlägt fehl, wenn API-Schemas geändert, der Frontend-Client aber nicht neu erzeugt wurde."""
    assert FRONTEND_SCHEMA.read_text(encoding="utf-8") == openapi_export.render(), (
        "frontend/src/api/openapi.json ist veraltet – scripts/gen-api-client.sh ausführen."
    )


def test_main_writes_file(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    assert openapi_export.main([str(target)]) == 0
    assert '"openapi"' in target.read_text(encoding="utf-8")
    assert openapi_export.main([]) == 2
