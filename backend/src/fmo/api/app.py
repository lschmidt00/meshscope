"""FastAPI-App-Factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fmo import __version__
from fmo.api.container import AppContainer
from fmo.api.errors import register_exception_handlers
from fmo.api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from fmo.api.routers import (
    discovery,
    health,
    health_scores,
    jobs,
    monitoring,
    networks,
    recommendations,
    reports,
    system,
    topology,
)
from fmo.api.security import RequireToken
from fmo.composition import Adapters, Services
from fmo.core.config import Settings
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.migrate import head_revision, upgrade_to_head

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"


def create_app(
    settings: Settings,
    *,
    api_token: SecretStr,
    database: Database | None = None,
    adapters: Adapters | None = None,
) -> FastAPI:
    """Erzeugt eine vollständig verdrahtete FastAPI-Anwendung.

    Args:
        settings: Anwendungskonfiguration.
        api_token: Bearer-Token für geschützte Endpunkte.
        database: Optional vorkonfigurierte Datenbank (Tests); sonst aus den Settings.
        adapters: Optional eigene Infrastruktur-Adapter (Tests); sonst Produktionsadapter.
    """
    settings.ensure_directories()
    db = database or Database(
        settings.effective_database_url,
        echo=settings.db_echo,
        busy_timeout_ms=settings.db_busy_timeout_ms,
    )
    services = Services.build(settings, db, adapters or Adapters.production(settings))
    container = AppContainer(settings=settings, database=db, api_token=api_token, services=services)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Backend startet",
            extra={"version": __version__, "environment": settings.environment.value},
        )
        container.schema_head = head_revision()
        if settings.db_run_migrations_on_startup:
            upgrade_to_head(container.database)
        await container.services.monitoring.start()
        try:
            yield
        finally:
            await container.services.monitoring.stop()
            await container.services.jobs.shutdown()
            container.database.dispose()
            logger.info("Backend beendet")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.container = container

    register_exception_handlers(app)

    # Reihenfolge: zuletzt hinzugefügte Middleware läuft zuerst.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER, "Content-Disposition"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(RequestContextMiddleware)

    public = APIRouter(prefix=API_PREFIX)
    public.include_router(health.router)

    protected = APIRouter(prefix=API_PREFIX, dependencies=[RequireToken])
    protected.include_router(system.router)
    protected.include_router(discovery.router)
    protected.include_router(jobs.router)
    protected.include_router(networks.router)
    protected.include_router(topology.router)
    protected.include_router(health_scores.router)
    protected.include_router(recommendations.router)
    protected.include_router(monitoring.router)
    protected.include_router(reports.router)

    app.include_router(public)
    app.include_router(protected)
    return app
