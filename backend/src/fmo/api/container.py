"""Anwendungscontainer der HTTP-API und FastAPI-Dependencies."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr

from fmo.composition import Services
from fmo.core.config import Settings
from fmo.infrastructure.persistence.database import Database


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    database: Database
    api_token: SecretStr
    services: Services
    started_monotonic: float = field(default_factory=time.monotonic)
    schema_head: str | None = None

    @property
    def uptime_seconds(self) -> float:
        return time.monotonic() - self.started_monotonic


def get_container(request: Request) -> AppContainer:
    container: AppContainer = request.app.state.container
    return container


def get_services(request: Request) -> Services:
    return get_container(request).services


ContainerDep = Annotated[AppContainer, Depends(get_container)]
ServicesDep = Annotated[Services, Depends(get_services)]
