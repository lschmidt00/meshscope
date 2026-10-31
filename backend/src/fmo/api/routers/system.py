"""Systeminformationen (geschützt)."""

from __future__ import annotations

import platform
import sys

from fastapi import APIRouter

from fmo import __version__
from fmo.api.container import ContainerDep
from fmo.api.schemas.health import SystemInfoResponse
from fmo.infrastructure.persistence.migrate import current_revision

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info", response_model=SystemInfoResponse, summary="Laufzeitinformationen")
def get_system_info(container: ContainerDep) -> SystemInfoResponse:
    settings = container.settings
    return SystemInfoResponse(
        app_name=settings.app_name,
        version=__version__,
        environment=settings.environment.value,
        python_version=sys.version.split()[0],
        platform=platform.platform(terse=True),
        data_dir=str(settings.data_dir),
        database_backend=container.database.engine.dialect.name,
        schema_revision=current_revision(container.database),
        schema_head=container.schema_head,
    )
