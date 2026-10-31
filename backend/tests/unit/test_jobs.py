from __future__ import annotations

import asyncio

import pytest

from fmo.application.jobs import JobRegistry, JobState, ProgressReporter
from fmo.core.errors import DeviceUnreachableError
from tests.fakes import FixedClock

pytestmark = pytest.mark.anyio


async def test_successful_job_reports_progress_and_result() -> None:
    registry = JobRegistry(FixedClock())

    async def work(progress: ProgressReporter) -> str:
        progress(0.5, "halb")
        progress(7.0, "über 100 %")
        return "fertig"

    job = registry.start("discovery", work)
    assert job.state is JobState.QUEUED
    finished = await registry.wait(job.id)
    assert finished.state is JobState.SUCCEEDED
    assert job.result == "fertig"
    assert job.progress == 1.0
    assert job.message == "über 100 %"
    assert job.started_at is not None
    assert job.finished_at is not None
    assert registry.latest("discovery") is job
    assert registry.running("discovery") is None


async def test_app_error_is_recorded() -> None:
    registry = JobRegistry(FixedClock())

    async def work(_progress: ProgressReporter) -> None:
        raise DeviceUnreachableError("weg")

    job = registry.start("discovery", work)
    await registry.wait(job.id)
    assert job.state is JobState.FAILED
    assert job.error_code == "device_unreachable"
    assert job.error_message == "weg"
    assert registry.latest("discovery") is None
    assert registry.latest("discovery", succeeded_only=False) is job


async def test_unexpected_error_is_hidden() -> None:
    registry = JobRegistry(FixedClock())

    async def work(_progress: ProgressReporter) -> None:
        raise RuntimeError("interne Details")

    job = registry.start("discovery", work)
    await registry.wait(job.id)
    assert job.error_code == "internal_error"
    assert "interne Details" not in (job.error_message or "")


async def test_shutdown_cancels_running_jobs() -> None:
    registry = JobRegistry(FixedClock())
    started = asyncio.Event()

    async def work(_progress: ProgressReporter) -> None:
        started.set()
        await asyncio.sleep(60)

    job = registry.start("discovery", work)
    await started.wait()
    assert registry.running("discovery") is job
    await registry.shutdown()
    assert job.state is JobState.FAILED
    assert job.error_code == "cancelled"


async def test_eviction_keeps_running_jobs() -> None:
    registry = JobRegistry(FixedClock(), max_jobs=2)
    gate = asyncio.Event()

    async def quick(_progress: ProgressReporter) -> int:
        return 1

    async def slow(_progress: ProgressReporter) -> int:
        await gate.wait()
        return 2

    first = registry.start("a", quick)
    await registry.wait(first.id)
    slow_job = registry.start("b", slow)
    third = registry.start("a", quick)
    assert registry.get(first.id) is None
    assert registry.get(slow_job.id) is slow_job
    fourth = registry.start("a", quick)  # nur laufende/nicht beendete übrig → kein Löschen möglich
    assert registry.get(fourth.id) is fourth
    gate.set()
    await registry.wait(slow_job.id)
    await registry.wait(third.id)
    await registry.wait(fourth.id)


async def test_wait_unknown_job_raises() -> None:
    registry = JobRegistry(FixedClock())
    with pytest.raises(KeyError):
        await registry.wait("gibt-es-nicht")
