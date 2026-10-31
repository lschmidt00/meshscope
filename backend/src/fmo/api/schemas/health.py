"""Schemas für Health- und Systemendpunkte."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ComponentHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "error"]
    latency_ms: float | None = None
    detail: str | None = None


class HealthResponse(BaseModel):
    """Liveness/Readiness. Bewusst ohne sensible Informationen, da ohne Token abrufbar."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "degraded"] = Field(
        description="'ok', wenn alle Prüfungen erfolgreich sind, sonst 'degraded' (HTTP 503)."
    )
    version: str
    uptime_s: float
    checks: dict[str, ComponentHealth]


class SystemInfoResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_name: str
    version: str
    environment: str
    python_version: str
    platform: str
    data_dir: str
    database_backend: str
    schema_revision: str | None
    schema_head: str | None
