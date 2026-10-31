"""Alembic-Umgebung.

Zwei Betriebsarten:

* **Programmatisch** (App-Start, Tests): Der Aufrufer übergibt eine offene Verbindung über
  ``config.attributes["connection"]``.
* **CLI** (``alembic upgrade head``): Die URL kommt aus ``sqlalchemy.url`` in der
  Konfiguration oder – falls nicht gesetzt – aus den Anwendungs-Settings.
"""

from __future__ import annotations

from typing import Any, Literal

from alembic import context
from alembic.autogenerate.api import AutogenContext
from sqlalchemy import Connection, create_engine

from fmo.infrastructure.persistence.orm import Base
from fmo.infrastructure.persistence.types import UTCDateTime

config = context.config
target_metadata = Base.metadata


def _resolve_url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from fmo.core.config import get_settings  # noqa: PLC0415 - nur im CLI-Modus benötigt

    settings = get_settings()
    settings.ensure_directories()
    return settings.effective_database_url


def _render_item(type_: str, obj: Any, _autogen_context: AutogenContext) -> str | Literal[False]:
    """Rendert Anwendungstypen als Standard-SQLAlchemy-Typen.

    So bleiben Migrationen eigenständig und brechen nicht, wenn sich Anwendungscode ändert.
    """
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


def _configure_and_run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # SQLite kann ALTER TABLE nur eingeschränkt; Batch-Modus baut Tabellen neu auf.
        render_as_batch=connection.dialect.name == "sqlite",
        compare_type=True,
        compare_server_default=True,
        render_item=_render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    context.configure(
        url=_resolve_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if isinstance(connection, Connection):
        _configure_and_run(connection)
        return
    engine = create_engine(_resolve_url())
    try:
        with engine.begin() as new_connection:
            _configure_and_run(new_connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
