"""SQLAlchemy-Implementierung des ``ReportRepositoryPort``."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from fmo.application.ports.repositories import NewReport, StoredReport
from fmo.infrastructure.persistence.orm import ReportRow


def _to_stored(row: ReportRow) -> StoredReport:
    return StoredReport(
        id=row.id,
        network_id=row.network_id,
        health_score_id=row.health_score_id,
        created_at=row.created_at,
        period_start=row.period_start,
        period_end=row.period_end,
        title=row.title,
        file_name=row.file_name,
        file_sha256=row.file_sha256,
        size_bytes=row.size_bytes,
        anonymized=row.anonymized,
    )


class SqlReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, report: NewReport) -> StoredReport:
        row = ReportRow(
            network_id=report.network_id,
            health_score_id=report.health_score_id,
            created_at=report.created_at,
            period_start=report.period_start,
            period_end=report.period_end,
            title=report.title,
            file_name=report.file_name,
            file_sha256=report.file_sha256,
            size_bytes=report.size_bytes,
            anonymized=report.anonymized,
        )
        self._session.add(row)
        self._session.flush()
        return _to_stored(row)

    def list(self, network_id: int) -> list[StoredReport]:
        rows = self._session.scalars(
            select(ReportRow)
            .where(ReportRow.network_id == network_id)
            .order_by(ReportRow.created_at.desc(), ReportRow.id.desc())
        )
        return [_to_stored(row) for row in rows]

    def get(self, network_id: int, report_id: int) -> StoredReport | None:
        row = self._session.get(ReportRow, report_id)
        if row is None or row.network_id != network_id:
            return None
        return _to_stored(row)

    def delete(self, report_id: int) -> None:
        self._session.execute(delete(ReportRow).where(ReportRow.id == report_id))
