"""Authentifizierung der lokalen API (Bearer-Token, siehe ADR-007)."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from fmo.api.container import ContainerDep
from fmo.core.errors import AuthenticationError

TOKEN_BYTES = 32

_bearer = HTTPBearer(auto_error=False, description="Sitzungstoken der Desktop-Shell")


def generate_api_token() -> str:
    """Erzeugt einen URL-sicheren Zufallstoken mit 256 Bit Entropie."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def require_api_token(
    container: ContainerDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    """Prüft den Bearer-Token in konstanter Zeit."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError
    expected = container.api_token.get_secret_value().encode()
    if not secrets.compare_digest(credentials.credentials.encode(), expected):
        raise AuthenticationError("Ungültiger API-Token.")


RequireToken = Depends(require_api_token)
