"""Gemeinsame Test-Fixtures."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from fmo.api.app import create_app
from fmo.core.config import Environment, Settings
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.migrate import upgrade_to_head

TEST_TOKEN = "t" * 48


@pytest.fixture
def anyio_backend() -> str:
    """Async-Tests (Marker ``anyio``) laufen auf asyncio – wie der Server."""
    return "asyncio"


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verhindert, dass FMO_*-Variablen oder eine .env des Entwicklers Tests beeinflussen."""
    import os

    for key in list(os.environ):
        if key.startswith("FMO_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        environment=Environment.TEST,
        data_dir=tmp_path / "data",
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        log_file_enabled=False,
        credential_store="memory",
        monitoring_enabled=False,
    )


@pytest.fixture
def database(settings: Settings) -> Iterator[Database]:
    settings.ensure_directories()
    db = Database(settings.effective_database_url)
    upgrade_to_head(db)
    yield db
    db.dispose()


@pytest.fixture
def session(database: Database) -> Iterator[Session]:
    with database.session() as db_session:
        yield db_session


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_TOKEN}"}
