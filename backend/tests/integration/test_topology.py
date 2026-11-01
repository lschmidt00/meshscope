from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from fmo.api.app import API_PREFIX, create_app
from fmo.application.ports.repositories import UnitOfWorkPort
from fmo.application.ports.topology import TopologyReading
from fmo.application.use_cases.networks import credential_ref_for
from fmo.application.use_cases.topology import RefreshTopology, TopologyQueries
from fmo.core.config import Settings
from fmo.core.errors import NotFoundError
from fmo.domain.models import (
    Credentials,
    DeviceType,
    DiscoveredDevice,
    MacAddress,
    MeshRole,
)
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.orm import MeshLinkRow, SnapshotNode, TopologySnapshot
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from fmo.infrastructure.security.credential_store import InMemoryCredentialStore
from tests.conftest import TEST_TOKEN
from tests.fakes import FIXTURES, FakeInspector, FakeTopologyReader, FixedClock, fake_adapters

RAW = json.loads((FIXTURES / "meshlist_topology.json").read_text(encoding="utf-8"))
MASTER_MAC = MacAddress.parse("60:B5:8D:00:00:01")
BOX_IP = ipaddress.IPv4Address("192.168.178.1")
CREDS = Credentials(username="fmo", password="richtig")
OWN = DiscoveredDevice(
    ip_address=BOX_IP,
    mac=MASTER_MAC,
    model="FRITZ!Box 6690 Cable",
    firmware_version="8.25",
    serial_number="60B58D000001",
    device_type=DeviceType.ROUTER,
    mesh_role=MeshRole.MASTER,
    tr064_available=True,
)
READING = TopologyReading(
    observation=parse_mesh_observation(
        RAW,
        ip_by_mac={
            MASTER_MAC: BOX_IP,
            MacAddress.parse("B6:FC:7D:00:00:02"): ipaddress.IPv4Address("192.168.178.26"),
        },
    ),
    device=OWN,
    mesh_available=True,
)


def _register(uow_factory: Callable[[], UnitOfWorkPort], store: InMemoryCredentialStore) -> int:
    with uow_factory() as uow:
        network = uow.networks.create(name="Zuhause", master_mac=MASTER_MAC)
        uow.networks.set_credential_ref(network.id, credential_ref_for(MASTER_MAC))
        uow.networks.upsert_devices(network.id, [OWN], FixedClock().now())
    store.save(credential_ref_for(MASTER_MAC), CREDS)
    return network.id


class TestRefreshTopologyUseCase:
    @pytest.fixture
    def setup(self, database: Database) -> tuple[RefreshTopology, TopologyQueries, int, FixedClock]:
        store = InMemoryCredentialStore()
        clock = FixedClock()

        def uow_factory() -> UnitOfWorkPort:
            return SqlUnitOfWork(database)

        network_id = _register(uow_factory, store)
        refresh = RefreshTopology(
            reader=FakeTopologyReader(reading=READING),
            uow_factory=uow_factory,
            credentials=store,
            clock=clock,
        )
        return refresh, TopologyQueries(uow_factory=uow_factory), network_id, clock

    def test_refresh_stores_snapshot_and_updates_inventory(
        self, setup: tuple[RefreshTopology, TopologyQueries, int, FixedClock], database: Database
    ) -> None:
        refresh, queries, network_id, _ = setup
        stored = refresh.execute(network_id)

        assert stored.summary.node_count == 9
        assert stored.summary.infrastructure_count == 6
        assert stored.summary.link_count == 9
        assert stored.summary.mesh_available

        reloaded = queries.latest(network_id)
        assert reloaded.topology.nodes == stored.topology.nodes
        assert reloaded.topology.links == stored.topology.links
        assert reloaded.topology.root_uid == "n-box"
        assert reloaded.summary.structure_hash == stored.topology.structure_hash()

        with SqlUnitOfWork(database) as uow:
            devices = {d.model: d for d in uow.networks.list_devices(network_id)}
        assert set(devices) == {
            "FRITZ!Box 6690 Cable",
            "FRITZ!Repeater 2400",
            "FRITZ!Box 7490",
            "FRITZ!WLAN Repeater 1750E",
            "FRITZ!Powerline 1260E",
            "FRITZ!Powerline 1220E",
        }
        assert devices["FRITZ!Box 6690 Cable"].serial_number == "60B58D000001"
        assert devices["FRITZ!Repeater 2400"].ip_address == "192.168.178.26"
        assert devices["FRITZ!Box 7490"].mesh_role is MeshRole.REPEATER

        with database.session() as session:
            linked = session.scalar(
                select(func.count())
                .select_from(SnapshotNode)
                .where(SnapshotNode.device_id.is_not(None))
            )
        assert linked == 6  # alle AVM-Knoten sind mit ihrem Inventareintrag verknüpft

    def test_history_and_queries(
        self, setup: tuple[RefreshTopology, TopologyQueries, int, FixedClock]
    ) -> None:
        refresh, queries, network_id, clock = setup
        first = refresh.execute(network_id)
        clock.advance(600)
        second = refresh.execute(network_id)

        assert queries.latest(network_id).summary.id == second.summary.id
        assert queries.get(network_id, first.summary.id).summary.captured_at == (
            second.summary.captured_at - timedelta(seconds=600)
        )
        page = queries.list_snapshots(network_id, limit=1, offset=0)
        assert page.total == 2
        assert [item.id for item in page.items] == [second.summary.id]
        assert queries.list_snapshots(network_id, limit=999, offset=-5).limit == 200

    def test_not_found_cases(
        self, setup: tuple[RefreshTopology, TopologyQueries, int, FixedClock]
    ) -> None:
        _, queries, network_id, _ = setup
        with pytest.raises(NotFoundError, match="noch keine Topologie"):
            queries.latest(network_id)
        with pytest.raises(NotFoundError, match="Snapshot 5"):
            queries.get(network_id, 5)
        with pytest.raises(NotFoundError):
            queries.list_snapshots(999)

    def test_snapshots_deleted_with_network(
        self, setup: tuple[RefreshTopology, TopologyQueries, int, FixedClock], database: Database
    ) -> None:
        refresh, _, network_id, _ = setup
        refresh.execute(network_id)
        with SqlUnitOfWork(database) as uow:
            uow.networks.delete(network_id)
        with database.session() as session:
            for model in (TopologySnapshot, SnapshotNode, MeshLinkRow):
                assert session.scalar(select(func.count()).select_from(model)) == 0

    def test_unit_of_work_topology_outside_context(self, database: Database) -> None:
        with pytest.raises(RuntimeError):
            _ = SqlUnitOfWork(database).topology


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    adapters = fake_adapters(
        inspector=FakeInspector(devices=[OWN]),
        topology=FakeTopologyReader(reading=READING),
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def test_topology_api_flow(api: TestClient) -> None:
    created = api.post(
        f"{API_PREFIX}/networks",
        json={"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"},
    )
    network_id = created.json()["network"]["id"]
    base = f"{API_PREFIX}/networks/{network_id}/topology"

    assert api.get(base).status_code == 404

    refreshed = api.post(f"{base}/refresh")
    assert refreshed.status_code == 201
    body = refreshed.json()
    assert refreshed.headers["location"].endswith(f"/snapshots/{body['snapshot_id']}")
    assert body["root_uid"] == "n-box"
    assert body["mesh_available"] is True
    assert body["stats"]["nodes_by_kind"] == {
        "mesh_master": 1,
        "mesh_repeater": 3,
        "avm_router": 0,
        "repeater": 0,
        "powerline": 2,
        "client": 3,
    }
    assert body["stats"]["max_hops"] == 3
    assert body["stats"]["unreachable_count"] == 0
    nodes = {n["uid"]: n for n in body["nodes"]}
    assert nodes["n-rep"]["kind"] == "mesh_repeater"
    assert nodes["n-rep"]["ip_address"] == "192.168.178.26"
    assert nodes["n-1750"]["parent_uid"] == "n-rep"
    uplink = next(link for link in body["links"] if link["uid"] == nodes["n-rep"]["uplink_uid"])
    assert uplink == {
        "uid": "nl-1",
        "source_uid": "n-box",
        "target_uid": "n-rep",
        "medium": "wlan",
        "band": "5GHz",
        "rate_rx_mbps": 1200.0,
        "rate_tx_mbps": 866.0,
        "max_rate_rx_mbps": 1201.0,
        "max_rate_tx_mbps": 1201.0,
        "rate_ratio": uplink["rate_ratio"],
        "signal_dbm": -58,
        "is_backhaul": True,
        "is_uplink": True,
        "placement_hint": None,
        "availability_pct": 100,
    }

    infra = api.get(base, params={"include_clients": "false"}).json()
    assert {n["kind"] for n in infra["nodes"]} == {"mesh_master", "mesh_repeater", "powerline"}
    assert all(link["is_backhaul"] for link in infra["links"])

    api.post(f"{base}/refresh")
    page = api.get(f"{base}/snapshots", params={"limit": 1}).json()
    assert page["total"] == 2
    assert len(page["items"]) == 1
    snapshot = api.get(f"{base}/snapshots/{body['snapshot_id']}").json()
    assert snapshot["snapshot_id"] == body["snapshot_id"]

    assert api.get(f"{base}/snapshots/9999").status_code == 404
    assert api.get(f"{base}/snapshots", params={"limit": 0}).status_code == 422
    assert api.get(f"{API_PREFIX}/networks/999/topology").status_code == 404
    assert api.post(f"{API_PREFIX}/networks/999/topology/refresh").status_code == 404
