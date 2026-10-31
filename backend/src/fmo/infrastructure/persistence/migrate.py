"""Programmatische Schema-Migration beim Anwendungsstart."""

from __future__ import annotations

import logging

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from fmo.infrastructure.persistence.database import Database

logger = logging.getLogger(__name__)

SCRIPT_LOCATION = "fmo.infrastructure.persistence:migrations"


def _alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", SCRIPT_LOCATION)
    return config


def head_revision() -> str | None:
    """Neueste verfügbare Schema-Revision."""
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def current_revision(database: Database) -> str | None:
    """Aktuell in der Datenbank eingespielte Revision (``None`` = leere Datenbank)."""
    with database.engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def upgrade_to_head(database: Database) -> None:
    """Spielt alle ausstehenden Migrationen in einer Transaktion ein."""
    before = current_revision(database)
    target = head_revision()
    if before == target:
        logger.info("Datenbankschema ist aktuell", extra={"revision": before})
        return
    config = _alembic_config()
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    logger.info("Datenbankschema migriert", extra={"from_revision": before, "to_revision": target})


def downgrade_to(database: Database, revision: str) -> None:
    """Setzt das Schema auf eine ältere Revision zurück (für Tests und Notfälle)."""
    config = _alembic_config()
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)
