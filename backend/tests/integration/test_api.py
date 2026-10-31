from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from fmo import __version__
from fmo.api.app import API_PREFIX, create_app
from fmo.core.config import Settings
from fmo.core.errors import DeviceUnreachableError, NotFoundError
from fmo.infrastructure.persistence.database import DatabaseStatus
from fmo.infrastructure.persistence.migrate import downgrade_to
from tests.conftest import TEST_TOKEN

PROBLEM_JSON = "application/problem+json"


class TestHealth:
    def test_ok_without_token(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["version"] == __version__
        assert body["checks"]["database"]["status"] == "ok"
        assert body["checks"]["schema"]["status"] == "ok"
        assert body["uptime_s"] >= 0

    def test_degraded_when_database_unavailable(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        database = client.app.state.container.database  # type: ignore[attr-defined]
        monkeypatch.setattr(
            database, "check", lambda: DatabaseStatus(ok=False, latency_ms=1.0, detail="Boom")
        )
        response = client.get(f"{API_PREFIX}/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["checks"]["database"] == {
            "status": "error",
            "latency_ms": 1.0,
            "detail": "Boom",
        }
        assert "schema" not in body["checks"]

    def test_degraded_when_schema_outdated(self, client: TestClient) -> None:
        downgrade_to(client.app.state.container.database, "base")  # type: ignore[attr-defined]
        response = client.get(f"{API_PREFIX}/health")
        assert response.status_code == 503
        assert response.json()["checks"]["schema"] == {
            "status": "error",
            "latency_ms": None,
            "detail": "schema_outdated",
        }

    def test_response_carries_request_id(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/health", headers={"X-Request-ID": "abc-123"})
        assert response.headers["x-request-id"] == "abc-123"

    def test_invalid_request_id_is_replaced(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/health", headers={"X-Request-ID": "bad id\x7f"})
        assert response.headers["x-request-id"] != "bad id\x7f"
        assert len(response.headers["x-request-id"]) == 32


class TestAuthentication:
    def test_missing_token(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/system/info")
        assert response.status_code == 401
        assert response.headers["content-type"] == PROBLEM_JSON
        assert response.headers["www-authenticate"] == "Bearer"
        body = response.json()
        assert body["code"] == "unauthorized"
        assert body["type"] == "urn:fmo:problem:unauthorized"
        assert body["instance"] == f"{API_PREFIX}/system/info"
        assert body["request_id"]

    def test_wrong_token(self, client: TestClient) -> None:
        response = client.get(
            f"{API_PREFIX}/system/info", headers={"Authorization": "Bearer " + "x" * 48}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Ungültiger API-Token."

    def test_wrong_scheme(self, client: TestClient) -> None:
        response = client.get(
            f"{API_PREFIX}/system/info", headers={"Authorization": f"Basic {TEST_TOKEN}"}
        )
        assert response.status_code == 401

    def test_valid_token(self, client: TestClient, auth_headers: dict[str, str]) -> None:
        response = client.get(f"{API_PREFIX}/system/info", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["version"] == __version__
        assert body["environment"] == "test"
        assert body["database_backend"] == "sqlite"
        assert body["schema_revision"] == body["schema_head"]
        assert body["schema_head"] is not None


class TestHostAndCors:
    def test_foreign_host_header_rejected(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/health", headers={"Host": "evil.example"})
        assert response.status_code == 400

    def test_cors_allows_tauri_origin(self, client: TestClient) -> None:
        response = client.options(
            f"{API_PREFIX}/system/info",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://tauri.localhost"

    def test_cors_rejects_foreign_origin(self, client: TestClient) -> None:
        response = client.options(
            f"{API_PREFIX}/system/info",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in response.headers


class TestErrorHandling:
    @pytest.fixture
    def error_client(self, settings: Settings) -> Iterator[TestClient]:
        app = create_app(settings, api_token=SecretStr(TEST_TOKEN))
        _add_failing_routes(app)
        with TestClient(app, raise_server_exceptions=False) as test_client:
            yield test_client

    def test_unknown_route_is_problem_json(self, client: TestClient) -> None:
        response = client.get(f"{API_PREFIX}/does-not-exist")
        assert response.status_code == 404
        assert response.headers["content-type"] == PROBLEM_JSON
        assert response.json()["code"] == "not_found"

    def test_app_error_mapping(self, error_client: TestClient) -> None:
        response = error_client.get("/boom/not-found")
        assert response.status_code == 404
        assert response.json()["details"] == {"id": 7}

        response = error_client.get("/boom/unreachable")
        assert response.status_code == 502
        assert response.json()["code"] == "device_unreachable"

    def test_validation_error_does_not_echo_input(self, error_client: TestClient) -> None:
        response = error_client.get("/boom/validate", params={"count": "geheim-passwort"})
        assert response.status_code == 422
        body = response.json()
        assert body["code"] == "validation_error"
        assert body["errors"][0]["loc"] == ["query", "count"]
        assert "geheim-passwort" not in response.text

    def test_unexpected_error_hides_internals(self, error_client: TestClient) -> None:
        response = error_client.get("/boom/crash", headers={"X-Request-ID": "crash-1"})
        assert response.status_code == 500
        assert response.headers["content-type"] == PROBLEM_JSON
        body = response.json()
        assert body["code"] == "internal_error"
        assert body["request_id"] == "crash-1"
        assert "geheimes Detail" not in response.text


def _add_failing_routes(app: FastAPI) -> None:
    router = APIRouter(prefix="/boom")

    @router.get("/not-found")
    def not_found() -> None:
        raise NotFoundError(details={"id": 7})

    @router.get("/unreachable")
    def unreachable() -> None:
        raise DeviceUnreachableError

    @router.get("/validate")
    def validate(count: int) -> int:
        return count

    @router.get("/crash")
    def crash() -> None:
        raise RuntimeError("geheimes Detail")

    app.include_router(router)


def test_openapi_schema_available(client: TestClient) -> None:
    response = client.get(f"{API_PREFIX}/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert f"{API_PREFIX}/health" in paths
    assert f"{API_PREFIX}/system/info" in paths


def test_migrations_can_be_disabled(settings: Settings) -> None:
    no_migrate = settings.model_copy(update={"db_run_migrations_on_startup": False})
    app = create_app(no_migrate, api_token=SecretStr(TEST_TOKEN))
    with TestClient(app) as test_client:
        response = test_client.get(f"{API_PREFIX}/health")
    assert response.status_code == 503
