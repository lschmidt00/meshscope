"""Endpunkte für PDF-Berichte."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Response, status

from fmo.api.container import ServicesDep
from fmo.api.schemas.reports import ReportCreate, ReportRead

router = APIRouter(prefix="/networks/{network_id}/reports", tags=["reports"])


@router.post(
    "",
    response_model=ReportRead,
    status_code=status.HTTP_201_CREATED,
    summary="PDF-Bericht erzeugen",
    description="Erzeugt einen Bericht aus dem neuesten Health-Score, den Empfehlungen, der "
    "Standortberatung und dem Verlauf des Zeitraums. Die Erzeugung dauert typischerweise unter "
    "einer Sekunde und läuft daher synchron.",
)
def create_report(
    network_id: int, body: ReportCreate, services: ServicesDep, response: Response
) -> ReportRead:
    stored = services.generate_report.execute(
        network_id, period_days=body.period_days, anonymize=body.anonymize
    )
    response.headers["Location"] = f"/api/v1/networks/{network_id}/reports/{stored.id}"
    return ReportRead.from_stored(stored)


@router.get("", response_model=list[ReportRead], summary="Berichte, neueste zuerst")
def list_reports(network_id: int, services: ServicesDep) -> list[ReportRead]:
    return [ReportRead.from_stored(r) for r in services.reports.list(network_id)]


@router.get("/{report_id}", response_model=ReportRead, summary="Metadaten eines Berichts")
def get_report(network_id: int, report_id: int, services: ServicesDep) -> ReportRead:
    return ReportRead.from_stored(services.reports.get(network_id, report_id))


@router.get(
    "/{report_id}/file",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "PDF-Datei"}},
    summary="PDF herunterladen",
)
def download_report(network_id: int, report_id: int, services: ServicesDep) -> Response:
    file = services.reports.file(network_id, report_id)
    return Response(
        content=file.content,
        media_type=file.media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.download_name)}",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/{report_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Bericht inkl. Datei löschen"
)
def delete_report(network_id: int, report_id: int, services: ServicesDep) -> Response:
    services.reports.delete(network_id, report_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
