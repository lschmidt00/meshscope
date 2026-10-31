"""Verwaltung asynchroner Hintergrund-Jobs (z. B. Netzwerkscans), siehe ADR-006.

Jobs laufen als ``asyncio``-Tasks im Event-Loop des Servers. Der Status wird im
Arbeitsspeicher gehalten; die Registry behält nur die letzten ``max_jobs`` Einträge.
Persistenz in der Tabelle ``scan_job`` folgt mit der Historien-Funktion (Phase 7).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from fmo.application.ports.clock import ClockPort
from fmo.core.errors import AppError

logger = logging.getLogger(__name__)

ProgressReporter = Callable[[float, str], None]
JobFunction = Callable[[ProgressReporter], Awaitable[Any]]


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(slots=True)
class Job:
    id: str
    kind: str
    created_at: datetime
    state: JobState = JobState.QUEUED
    progress: float = 0.0
    message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: Any = None
    error_code: str | None = None
    error_message: str | None = None
    _task: asyncio.Task[None] | None = field(default=None, repr=False)

    @property
    def done(self) -> bool:
        return self.state in {JobState.SUCCEEDED, JobState.FAILED}


class JobRegistry:
    def __init__(self, clock: ClockPort, *, max_jobs: int = 50) -> None:
        self._clock = clock
        self._max_jobs = max_jobs
        self._jobs: OrderedDict[str, Job] = OrderedDict()

    def start(self, kind: str, function: JobFunction) -> Job:
        """Startet einen Job im laufenden Event-Loop und gibt ihn sofort zurück."""
        job = Job(id=uuid.uuid4().hex, kind=kind, created_at=self._clock.now())
        self._jobs[job.id] = job
        self._evict()
        job._task = asyncio.get_running_loop().create_task(self._run(job, function))
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def latest(self, kind: str, *, succeeded_only: bool = True) -> Job | None:
        for job in reversed(self._jobs.values()):
            if job.kind == kind and (not succeeded_only or job.state is JobState.SUCCEEDED):
                return job
        return None

    def running(self, kind: str) -> Job | None:
        for job in self._jobs.values():
            if job.kind == kind and not job.done:
                return job
        return None

    async def wait(self, job_id: str) -> Job:
        """Wartet auf das Ende eines Jobs (für Tests und CLI)."""
        job = self._jobs[job_id]
        if job._task is not None:
            await asyncio.shield(job._task)
        return job

    async def shutdown(self) -> None:
        """Bricht laufende Jobs beim Herunterfahren ab."""
        tasks = [job._task for job in self._jobs.values() if job._task and not job._task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, job: Job, function: JobFunction) -> None:
        job.state = JobState.RUNNING
        job.started_at = self._clock.now()

        def report(fraction: float, message: str) -> None:
            job.progress = min(max(fraction, 0.0), 1.0)
            job.message = message

        try:
            job.result = await function(report)
        except asyncio.CancelledError:
            job.state = JobState.FAILED
            job.error_code = "cancelled"
            job.error_message = "Der Job wurde abgebrochen."
            job.finished_at = self._clock.now()
            raise
        except AppError as exc:
            self._fail(job, exc.code, exc.message)
        except Exception:
            logger.exception("Job %s (%s) fehlgeschlagen", job.id, job.kind)
            self._fail(job, AppError.code, AppError.default_message)
        else:
            job.state = JobState.SUCCEEDED
            job.progress = 1.0
            job.finished_at = self._clock.now()

    def _fail(self, job: Job, code: str, message: str) -> None:
        job.state = JobState.FAILED
        job.error_code = code
        job.error_message = message
        job.finished_at = self._clock.now()

    def _evict(self) -> None:
        while len(self._jobs) > self._max_jobs:
            oldest_id = next((job_id for job_id, job in self._jobs.items() if job.done), None)
            if oldest_id is None:
                return
            del self._jobs[oldest_id]
