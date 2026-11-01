from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from fmo.api.app import API_PREFIX, create_app
from fmo.application.ports.repositories import SnapshotSummary, UnitOfWorkPort
from fmo.application.ports.topology import TopologyReading
from fmo.application.use_cases.health import (
    ComputeHealthScore,
    HealthQueries,
    history_from_summaries,
)
from fmo.application.use_cases.networks import credential_ref_for
from fmo.application.use_cases.topology import RefreshTopology
from fmo.core.config import Settings
from fmo.core.errors import NotFoundError
from fmo.domain.models import (
    Credentials,
    DeviceType,
    DiscoveredDevice,
    Grade,
    HealthCategory,
    MacAddress,
    MeshRole,
)
from fmo.domain.scoring.scorer import HealthScorer
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.orm import HealthScoreComponentRow, HealthScoreRow
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from fmo.infrastructure.security.credential_store import InMemoryCredentialStore
from tests.conftest import TEST_TOKEN
from tests.fakes import FIXTURES, FakeInspector, FakeTopologyReader, FixedClock, fake_adapters

RAW = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
MASTER_MAC = MacAddress.parse("60:B5:8D:00:00:01")
CREDS = Credentials(username="fmo", password="richtig")
OBSERVATION = parse_mesh_observation(RAW)
BOX = next(n for n in OBSERVATION.nodes if n.mac == MASTER_MAC)
OWN = DiscoveredDevice(
    ip_address=BOX.ip_address,
    mac=MASTER_MAC,
    model="FRITZ!Box 6690 Cable",
    firmware_version="8.25",
    device_type=DeviceType.ROUTER,
    mesh_role=MeshRole.MASTER,
    tr064_available=True,
)
READING = TopologyReading(observation=OBSERVATION, device=OWN, mesh_available=True)


def _summary(i: int, structure: str, minutes: int) -> SnapshotSummary:
    from datetime import UTC, datetime

    return SnapshotSummary(
        id=i,
        network_id=1,
        captured_at=datetime(2026, 11, 1, 12, tzinfo=UTC) + timedelta(minutes=minutes),
        structure_hash=structure,
        mesh_available=True,
        node_count=1,
        infrastructure_count=1,
        link_count=0,
    )


def test_history_from_summaries_counts_changes_in_time_order() -> None:
    summaries = [
        _summary(3, "b", 20),
        _summary(1, "a", 0),
        _summary(2, "a", 10),
        _summary(4, "a", 30),
    ]
    history = history_from_summaries(summaries)
    assert history.snapshot_count == 4
    assert history.structure_changes == 2  # a → a → b → a
    assert history_from_summaries([]).structure_changes == 0


class World:
    def __init__(self, database: Database) -> None:
        self.store = InMemoryCredentialStore()
        self.clock = FixedClock()

        def uow_factory() -> UnitOfWorkPort:
            return SqlUnitOfWork(database)

        self.uow_factory: Callable[[], UnitOfWorkPort] = uow_factory
        with uow_factory() as uow:
            network = uow.networks.create(name="Zuhause", master_mac=MASTER_MAC)
            uow.networks.set_credential_ref(network.id, credential_ref_for(MASTER_MAC))
            uow.networks.upsert_devices(network.id, [OWN], self.clock.now())
        self.network_id = network.id
        self.store.save(credential_ref_for(MASTER_MAC), CREDS)
        self.reader = FakeTopologyReader(reading=READING)
        self.refresh = RefreshTopology(
            reader=self.reader, uow_factory=uow_factory, credentials=self.store, clock=self.clock
        )
        self.compute = ComputeHealthScore(
            uow_factory=uow_factory, clock=self.clock, scorer=HealthScorer(), refresh=self.refresh
        )
        self.queries = HealthQueries(uow_factory=uow_factory)


@pytest.fixture
def world(database: Database) -> World:
    return World(database)


def test_snapshot_roundtrip_keeps_radios_and_new_fields(world: World) -> None:
    stored = world.refresh.execute(world.network_id)
    with world.uow_factory() as uow:
        reloaded = uow.topology.latest(world.network_id)
    assert reloaded is not None
    assert reloaded.topology.radios == stored.topology.radios
    assert len(reloaded.topology.radios) == 14
    assert reloaded.topology.nodes == stored.topology.nodes
    assert reloaded.topology.links == stored.topology.links
    assert any(n.supports_5ghz is False for n in reloaded.topology.clients)
    assert all(link.availability_pct is not None for link in reloaded.topology.links)


def test_compute_from_latest_snapshot_and_reload(world: World, database: Database) -> None:
    world.refresh.execute(world.network_id)
    stored = world.compute.execute(world.network_id)

    assert stored.score.total == 85.0
    assert stored.score.grade is Grade.B
    reloaded = world.queries.latest(world.network_id)
    assert reloaded.score == stored.score
    assert reloaded.snapshot_id == stored.snapshot_id
    stability = reloaded.score.component(HealthCategory.STABILITY)
    assert stability.metrics["structure_changes"] == 0
    assert [f.code for f in stability.findings].count("repeater_too_far") == 2

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(HealthScoreComponentRow)) == 6


def test_compute_with_refresh_and_history(world: World) -> None:
    first = world.compute.execute(world.network_id, refresh=True)
    world.clock.advance(1800)
    world.reader.reading = TopologyReading(
        observation=type(OBSERVATION)(
            nodes=OBSERVATION.nodes,
            links=tuple(link for link in OBSERVATION.links if link.uid != "nl-264"),
        ),
        device=OWN,
        mesh_available=True,
    )  # Repeater 2400 verliert die 5-GHz-Anbindung → Strukturwechsel
    second = world.compute.execute(world.network_id, refresh=True)

    stability = second.score.component(HealthCategory.STABILITY)
    assert stability.metrics["structure_changes"] == 1
    assert "topology_changes" in [f.code for f in stability.findings]
    assert second.snapshot_id != first.snapshot_id

    again = world.compute.execute(world.network_id, snapshot_id=first.snapshot_id)
    assert again.score.component(HealthCategory.STABILITY).metrics["structure_changes"] == 0

    page = world.queries.list_scores(world.network_id, limit=2)
    assert page.total == 3
    assert [item.id for item in page.items] == [again.id, second.id]
    assert world.queries.get(world.network_id, first.id).score.total == first.score.total
    assert world.queries.list_scores(world.network_id, limit=0, offset=-1).limit == 1


def test_errors(world: World) -> None:
    with pytest.raises(NotFoundError, match="keine Topologie"):
        world.compute.execute(world.network_id)
    with pytest.raises(NotFoundError, match="noch kein Health-Score"):
        world.queries.latest(world.network_id)
    with pytest.raises(NotFoundError, match="Health-Score 7"):
        world.queries.get(world.network_id, 7)
    with pytest.raises(NotFoundError):
        world.compute.execute(999)


def test_scores_deleted_with_network_and_snapshot_link_nulled(
    world: World, database: Database
) -> None:
    world.compute.execute(world.network_id, refresh=True)
    with database.session() as session:
        session.execute(
            HealthScoreRow.__table__.update().values(snapshot_id=None)  # type: ignore[attr-defined]
        )
    assert world.queries.latest(world.network_id).snapshot_id is None
    with world.uow_factory() as uow:
        uow.networks.delete(world.network_id)
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(HealthScoreRow)) == 0


def test_unit_of_work_health_outside_context(database: Database) -> None:
    with pytest.raises(RuntimeError):
        _ = SqlUnitOfWork(database).health


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    adapters = fake_adapters(
        inspector=FakeInspector(devices=[OWN]), topology=FakeTopologyReader(reading=READING)
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def test_health_api_flow(api: TestClient) -> None:
    network_id = api.post(
        f"{API_PREFIX}/networks",
        json={"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"},
    ).json()["network"]["id"]
    base = f"{API_PREFIX}/networks/{network_id}/health-scores"

    assert api.post(base).status_code == 404  # noch keine Topologie
    assert api.get(f"{base}/latest").status_code == 404

    created = api.post(base, params={"refresh": "true"})
    assert created.status_code == 201
    body = created.json()
    assert created.headers["location"].endswith(f"/health-scores/{body['id']}")
    assert body["total"] == 85.0
    assert body["grade"] == "B"
    assert body["algorithm_version"] == "1.0.0"
    assert body["weights_name"] == "v1"
    assert [c["category"] for c in body["components"]] == [
        "signal",
        "stability",
        "channel",
        "interference",
        "load",
        "roaming",
    ]
    assert body["findings"][0]["severity"] == "warning"
    assert body["findings"][0]["code"] == "repeater_too_far"
    assert sum(c["weight"] for c in body["components"]) == pytest.approx(1.0)

    assert api.get(f"{base}/latest").json()["id"] == body["id"]
    second = api.post(base, params={"snapshot_id": body["snapshot_id"]}).json()
    history = api.get(base, params={"limit": 10}).json()
    assert history["total"] == 2
    assert history["items"][0]["id"] == second["id"]
    assert history["items"][0]["category_scores"]["channel"] == 100.0
    assert api.get(f"{base}/{body['id']}").json()["total"] == 85.0
    assert api.get(f"{base}/999").status_code == 404
    assert api.post(base, params={"snapshot_id": 0}).status_code == 422
