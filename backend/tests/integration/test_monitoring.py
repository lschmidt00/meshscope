from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from fmo.api.app import API_PREFIX, create_app
from fmo.application.monitoring import MonitoringService
from fmo.application.use_cases.monitoring import ApplyRetention, MeasurementQueries
from fmo.application.use_cases.networks import NetworkQueries
from fmo.application.use_cases.recommendations import GenerateRecommendations
from fmo.core.config import Settings
from fmo.core.errors import ConflictError, DeviceUnreachableError, NotFoundError, ValidationError
from fmo.domain.models import MeasurementResolution, MeasurementSubject
from fmo.domain.monitoring.metrics import MeasurementPoint
from fmo.domain.monitoring.retention import RetentionPolicy
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.orm import HealthScoreRow, Measurement, TopologySnapshot
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from tests.conftest import TEST_TOKEN
from tests.fakes import FakeInspector, FakeTopologyReader, FixedClock, fake_adapters
from tests.integration.test_health import OWN, READING, World

pytestmark = pytest.mark.anyio


@pytest.fixture
def world(database: Database) -> World:
    return World(database)


def generator(world: World) -> GenerateRecommendations:
    return GenerateRecommendations(
        compute_health=world.compute,
        uow_factory=world.uow_factory,
        clock=world.clock,
        engine=RecommendationEngine(),
    )


def count(database: Database, model: type, *where: object) -> int:
    with database.session() as session:
        return int(session.scalar(select(func.count()).select_from(model).where(*where)) or 0)  # type: ignore[arg-type]


async def test_analysis_records_measurements_only_for_fresh_data(
    world: World, database: Database
) -> None:
    run = generator(world)
    run.execute(world.network_id, refresh_topology=True)
    assert count(database, Measurement) == 85
    run.execute(world.network_id, refresh_topology=False)
    assert count(database, Measurement) == 85


async def test_measurement_queries(world: World) -> None:
    run = generator(world)
    run.execute(world.network_id, refresh_topology=True)
    world.clock.advance(900)
    run.execute(world.network_id, refresh_topology=True)
    queries = MeasurementQueries(uow_factory=world.uow_factory, clock=world.clock)

    health = queries.series(world.network_id, "network.health_score")
    assert len(health) == 1
    assert health[0].label == "Netzwerk"
    assert [p.value for p in health[0].series.points] == [85.0, 85.0]

    links = queries.series(world.network_id, "link.signal_dbm")
    assert len(links) == 6
    assert "FRITZ!Repeater 2400 · 5 GHz" in {s.label for s in links}
    single = queries.series(
        world.network_id, "link.signal_dbm", subject_key=links[0].series.subject_key
    )
    assert len(single) == 1

    catalog = queries.catalog(world.network_id)
    assert catalog[0].metric == "network.health_score"
    assert {item.metric for item in catalog} >= {
        "radio.channel_utilization_pct",
        "client.signal_dbm",
    }

    with pytest.raises(ValidationError, match="Unbekannte Metrik"):
        queries.series(world.network_id, "foo.bar")
    with pytest.raises(ValidationError, match="Zeitraum"):
        queries.series(
            world.network_id, "network.health_score", start=world.clock.now(), end=world.clock.now()
        )
    with pytest.raises(NotFoundError):
        queries.series(999, "network.health_score")


async def test_retention_compacts_and_thins(world: World, database: Database) -> None:
    run = generator(world)
    # 3 Messläufe vor 10 Tagen innerhalb einer Stunde, Struktur unverändert
    world.clock.advance(-10 * 86400)
    for _ in range(3):
        run.execute(world.network_id, refresh_topology=True)
        world.clock.advance(900)
    world.clock.advance(10 * 86400)
    run.execute(world.network_id, refresh_topology=True)  # aktueller Lauf

    assert count(database, TopologySnapshot) == 4
    assert count(database, HealthScoreRow) == 4
    retention = ApplyRetention(
        uow_factory=world.uow_factory, clock=world.clock, policy=RetentionPolicy()
    )
    report = retention.execute()

    assert report.raw_deleted == 3 * 85
    assert report.aggregated_hours == 85
    assert report.snapshots_deleted == 2  # erster des Tages bleibt, aktueller bleibt
    assert report.scores_deleted == 2  # letzter der Stunde bleibt
    assert (
        count(database, Measurement, Measurement.resolution == MeasurementResolution.HOURLY) == 85
    )
    assert count(database, Measurement, Measurement.resolution == MeasurementResolution.RAW) == 85

    queries = MeasurementQueries(uow_factory=world.uow_factory, clock=world.clock)
    history = queries.series(
        world.network_id, "network.health_score", start=world.clock.now() - timedelta(days=30)
    )
    assert len(history[0].series.points) == 2  # Stundenmittel + aktueller Rohwert

    again = retention.execute()
    assert again.raw_deleted == 0
    assert again.snapshots_deleted == 0


async def test_retention_drops_old_hourly_values(world: World, database: Database) -> None:
    old = world.clock.now() - timedelta(days=400)
    with SqlUnitOfWork(database) as uow:
        uow.measurements.add_many(
            world.network_id,
            [
                MeasurementPoint(
                    MeasurementSubject.NETWORK, "network", "network.health_score", 70, "Punkte", old
                )
            ],
        )
    retention = ApplyRetention(
        uow_factory=world.uow_factory, clock=world.clock, policy=RetentionPolicy()
    )
    first = retention.execute()
    assert first.aggregated_hours == 1
    assert first.hourly_deleted == 1  # sofort zu alt
    assert count(database, Measurement) == 0


class TestMonitoringService:
    def _service(self, world: World, analyze: object, **kwargs: object) -> MonitoringService:
        retention = ApplyRetention(
            uow_factory=world.uow_factory, clock=world.clock, policy=RetentionPolicy()
        )
        lister = NetworkQueries(
            uow_factory=world.uow_factory, credentials=world.store
        ).list_networks
        return MonitoringService(
            list_networks=lister,
            analyze=analyze,  # type: ignore[arg-type]
            retention=retention,
            clock=world.clock,
            enabled=kwargs.pop("enabled", True),  # type: ignore[arg-type]
            interval_minutes=1,
            initial_delay_s=kwargs.pop("initial_delay_s", 0.0),  # type: ignore[arg-type]
            **kwargs,  # type: ignore[arg-type]
        )

    async def test_run_once_records_results(self, world: World) -> None:
        service = self._service(world, lambda network_id: 85.0)
        results = await service.run_once()
        assert [(r.ok, r.health_total, r.network_name) for r in results] == [
            (True, 85.0, "Zuhause")
        ]
        status = service.status
        assert status.last_run_finished_at == world.clock.now()
        assert status.results[world.network_id].message == "Messung erfolgreich"
        assert not status.running

    async def test_errors_are_isolated(self, world: World) -> None:
        def unreachable(network_id: int) -> float:
            raise DeviceUnreachableError("FRITZ!Box nicht erreichbar")

        results = await self._service(world, unreachable).run_once()
        assert results[0].ok is False
        assert results[0].message == "FRITZ!Box nicht erreichbar"

        def broken(network_id: int) -> float:
            raise RuntimeError("geheimes Detail")

        results = await self._service(world, broken).run_once()
        assert results[0].message == "Ein interner Fehler ist aufgetreten."

    async def test_networks_without_credentials_are_skipped(self, world: World) -> None:
        with world.uow_factory() as uow:
            uow.networks.set_credential_ref(world.network_id, None)
        calls: list[int] = []
        await self._service(world, calls.append).run_once()
        assert calls == []

    async def test_run_now_rejects_parallel_runs(self, world: World) -> None:
        gate = asyncio.Event()
        loop = asyncio.get_running_loop()

        def slow(network_id: int) -> float:
            asyncio.run_coroutine_threadsafe(gate.wait(), loop).result(timeout=5)
            return 1.0

        service = self._service(world, slow)
        first = asyncio.create_task(service.run_now())
        await asyncio.sleep(0.05)
        assert service.status.running
        with pytest.raises(ConflictError):
            await service.run_now()
        gate.set()
        await first

    async def test_loop_runs_and_stops(self, world: World) -> None:
        calls: list[int] = []

        def analyze(network_id: int) -> float:
            calls.append(network_id)
            return 1.0

        service = self._service(world, analyze)
        await service.start()
        await service.start()  # idempotent
        for _ in range(100):
            if calls and service.status.last_retention_at is not None:
                break
            await asyncio.sleep(0.02)
        assert calls == [world.network_id]
        assert service.status.next_run_at is not None
        await service.stop()
        await service.stop()
        assert service.status.next_run_at is None

    async def test_disabled_service_does_not_start(self, world: World) -> None:
        service = self._service(world, lambda network_id: 1.0, enabled=False)
        await service.start()
        assert service.status.next_run_at is None


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    adapters = fake_adapters(
        inspector=FakeInspector(devices=[OWN]),
        topology=FakeTopologyReader(reading=READING),
        clock=FixedClock(),
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def test_monitoring_api_flow(api: TestClient) -> None:
    network_id = api.post(
        f"{API_PREFIX}/networks",
        json={"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"},
    ).json()["network"]["id"]

    status = api.get(f"{API_PREFIX}/monitoring/status").json()
    assert status["enabled"] is False
    assert status["results"] == []

    ran = api.post(f"{API_PREFIX}/monitoring/run").json()
    assert ran["results"][0]["ok"] is True
    assert ran["results"][0]["health_total"] == 85.0
    assert ran["last_run_finished_at"] is not None

    catalog = api.get(f"{API_PREFIX}/networks/{network_id}/measurements/catalog").json()
    assert catalog[0]["metric"] == "network.health_score"
    link_metric = next(item for item in catalog if item["metric"] == "link.signal_dbm")
    assert len(link_metric["subjects"]) == 6

    series = api.get(
        f"{API_PREFIX}/networks/{network_id}/measurements",
        params={
            "metric": "link.signal_dbm",
            "from": "2026-10-01T00:00:00Z",
            "to": "2026-11-02T00:00:00Z",
        },
    ).json()
    assert len(series) == 6
    assert series[0]["unit"] == "dBm"
    assert series[0]["points"][0]["value"] < 0

    assert (
        api.get(
            f"{API_PREFIX}/networks/{network_id}/measurements", params={"metric": "x.y"}
        ).status_code
        == 422
    )
    assert api.get(f"{API_PREFIX}/networks/{network_id}/measurements").status_code == 422
    assert api.post(f"{API_PREFIX}/monitoring/retention").json()["raw_deleted"] == 0
