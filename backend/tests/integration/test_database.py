from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from fmo.core.errors import PersistenceError
from fmo.infrastructure.persistence import migrate
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.orm import Base


def test_sqlite_pragmas_applied(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{(tmp_path / 'p.sqlite3').as_posix()}", busy_timeout_ms=1234)
    try:
        with db.engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 1234
    finally:
        db.dispose()


def test_in_memory_database_shares_single_connection() -> None:
    db = Database("sqlite://")
    try:
        with db.engine.begin() as conn:
            conn.execute(text("CREATE TABLE t (x INTEGER)"))
        with db.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 0
    finally:
        db.dispose()


def test_check_reports_ok(database: Database) -> None:
    status = database.check()
    assert status.ok
    assert status.latency_ms >= 0
    assert status.detail is None


def test_check_reports_failure(tmp_path: Path) -> None:
    missing_dir = tmp_path / "does-not-exist" / "db.sqlite3"
    db = Database(f"sqlite:///{missing_dir.as_posix()}")
    try:
        status = db.check()
        assert not status.ok
        assert status.detail == "OperationalError"
    finally:
        db.dispose()


def test_session_rolls_back_on_non_db_error(database: Database) -> None:
    with pytest.raises(RuntimeError), database.session() as session:
        session.execute(
            text(
                "INSERT INTO mesh_network (name, master_mac, created_at, updated_at) "
                "VALUES ('x', 'AA:AA:AA:AA:AA:AA', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
        raise RuntimeError("abbrechen")
    with database.session() as session:
        assert session.execute(text("SELECT count(*) FROM mesh_network")).scalar() == 0


def test_session_wraps_sqlalchemy_errors(database: Database) -> None:
    with pytest.raises(PersistenceError) as exc_info, database.session() as session:
        session.execute(text("SELECT * FROM table_that_does_not_exist"))
    assert exc_info.value.details == {"reason": "OperationalError"}


def test_url_property(database: Database) -> None:
    assert database.url.startswith("sqlite:///")


class TestMigrations:
    def test_upgrade_creates_all_tables(self, database: Database) -> None:
        tables = set(inspect(database.engine).get_table_names())
        assert {"mesh_network", "device", "measurement", "alembic_version"} <= tables
        assert migrate.current_revision(database) == migrate.head_revision()

    def test_upgrade_is_idempotent(self, database: Database) -> None:
        migrate.upgrade_to_head(database)
        assert migrate.current_revision(database) == migrate.head_revision()

    def test_schema_matches_orm_models(self, database: Database) -> None:
        """Schlägt fehl, wenn ORM-Modelle geändert wurden, ohne eine Migration anzulegen."""
        from alembic.autogenerate import compare_metadata
        from alembic.runtime.migration import MigrationContext

        with database.engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            diff = compare_metadata(context, Base.metadata)
        assert diff == []

    def test_downgrade_and_upgrade_roundtrip(self, database: Database) -> None:
        migrate.downgrade_to(database, "base")
        assert migrate.current_revision(database) is None
        assert set(inspect(database.engine).get_table_names()) == {"alembic_version"}
        migrate.upgrade_to_head(database)
        assert migrate.current_revision(database) == migrate.head_revision()
