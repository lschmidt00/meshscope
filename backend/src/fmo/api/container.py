"""Anwendungscontainer: hält die prozessweiten Abhängigkeiten.

Bewusst ohne DI-Framework: Ein einfacher, typisierter Container, der im FastAPI-State
liegt und über Dependencies bereitgestellt wird, reicht aus und bleibt nachvollziehbar.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from pydantic import SecretStr

from fmo.core.config import Settings
from fmo.infrastructure.persistence.database import Database


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    database: Database
    api_token: SecretStr
    started_monotonic: float = field(default_factory=time.monotonic)
    schema_head: str | None = None

    @property
    def uptime_seconds(self) -> float:
        return time.monotonic() - self.started_monotonic


def get_container(request: Request) -> AppContainer:
    container: AppContainer = request.app.state.container
    return container


ContainerDep = Annotated[AppContainer, Depends(get_container)]
