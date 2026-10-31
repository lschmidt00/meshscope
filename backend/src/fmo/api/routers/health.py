"""Health-Endpunkt (ohne Authentifizierung, für Tauri-Readiness und Monitoring)."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from fmo import __version__
from fmo.api.container import ContainerDep
from fmo.api.schemas.health import ComponentHealth, HealthResponse
from fmo.infrastructure.persistence.migrate import current_revision

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness- und Readiness-Prüfung",
    responses={
        503: {"model": HealthResponse, "description": "Mindestens eine Prüfung schlägt fehl"}
    },
)
def get_health(container: ContainerDep, response: Response) -> HealthResponse:
    db_status = container.database.check()
    checks: dict[str, ComponentHealth] = {
        "database": ComponentHealth(
            status="ok" if db_status.ok else "error",
            latency_ms=db_status.latency_ms,
            detail=db_status.detail,
        )
    }
    if db_status.ok:
        checks["schema"] = _schema_check(container)

    healthy = all(check.status == "ok" for check in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        uptime_s=round(container.uptime_seconds, 3),
        checks=checks,
    )


def _schema_check(container: ContainerDep) -> ComponentHealth:
    revision = current_revision(container.database)
    if revision is not None and revision == container.schema_head:
        return ComponentHealth(status="ok")
    return ComponentHealth(status="error", detail="schema_outdated")
