"""Status von Hintergrund-Jobs."""

from __future__ import annotations

from fastapi import APIRouter

from fmo.api.container import ServicesDep
from fmo.api.schemas.discovery import JobRead
from fmo.core.errors import NotFoundError

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobRead, summary="Job-Status und Ergebnis")
def get_job(job_id: str, services: ServicesDep) -> JobRead:
    job = services.jobs.get(job_id)
    if job is None:
        raise NotFoundError(f"Job {job_id} wurde nicht gefunden.", details={"job_id": job_id})
    return JobRead.from_job(job)
