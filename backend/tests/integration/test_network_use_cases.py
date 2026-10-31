from __future__ import annotations

import ipaddress
from collections.abc import Callable

import pytest

from fmo.application.ports.repositories import UnitOfWorkPort
from fmo.application.use_cases.networks import (
    InspectDevice,
    NetworkQueries,
    RefreshNetworkDevices,
    RegisterNetwork,
    credential_ref_for,
    select_master,
)
from fmo.core.errors import (
    ConfigurationError,
    DeviceAuthenticationError,
    NotFoundError,
    ValidationError,
)
from fmo.domain.models import (
    Credentials,
    DeviceType,
    DiscoveredDevice,
    MacAddress,
    MeshRole,
)
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.repositories import SqlUnitOfWork
from fmo.infrastructure.security.credential_store import InMemoryCredentialStore
from tests.fakes import BOX_IP, REPEATER_IP, FakeInspector, FakeMacLookup, FixedClock

MASTER_MAC = MacAddress.parse("3C:A6:2F:01:02:AB")
REPEATER_MAC = MacAddress.parse("DC:39:6F:0A:0B:0C")
CREDS = Credentials(username="fmo", password="richtig")


def mesh_devices() -> list[DiscoveredDevice]:
    return [
        DiscoveredDevice(
            ip_address=BOX_IP,
            mac=MASTER_MAC,
            model="FRITZ!Box 7590 AX",
            firmware_version="7.57",
            device_type=DeviceType.ROUTER,
            mesh_role=MeshRole.MASTER,
            tr064_available=True,
        ),
        DiscoveredDevice(
            ip_address=REPEATER_IP,
            mac=REPEATER_MAC,
            model="FRITZ!Repeater 6000",
            firmware_version="7.58",
            device_type=DeviceType.REPEATER,
            mesh_role=MeshRole.REPEATER,
        ),
        DiscoveredDevice(ip_address=None, model="ohne MAC"),
    ]


class World:
    def __init__(self, database: Database) -> None:
        self.inspector = FakeInspector(devices=mesh_devices())
        self.mac_lookup = FakeMacLookup()
        self.credentials = InMemoryCredentialStore()
        self.clock = FixedClock()
        self.uow_factory: Callable[[], UnitOfWorkPort] = lambda: SqlUnitOfWork(database)
        inspect = InspectDevice(self.inspector, self.mac_lookup)
        common = {
            "inspect": inspect,
            "uow_factory": self.uow_factory,
            "credentials": self.credentials,
            "clock": self.clock,
        }
        self.register = RegisterNetwork(**common)  # type: ignore[arg-type]
        self.refresh = RefreshNetworkDevices(**common)  # type: ignore[arg-type]
        self.queries = NetworkQueries(uow_factory=self.uow_factory, credentials=self.credentials)


@pytest.fixture
def world(database: Database) -> World:
    return World(database)


def test_register_creates_network_devices_and_credentials(world: World) -> None:
    result = world.register.execute(BOX_IP, CREDS, name="Zuhause")

    assert result.created
    assert result.network.name == "Zuhause"
    assert result.network.master_mac == MASTER_MAC.value
    assert result.network.credential_ref == credential_ref_for(MASTER_MAC)
    assert [d.mac for d in result.devices] == [MASTER_MAC.value, REPEATER_MAC.value]
    master = result.devices[0]
    assert master.mesh_role is MeshRole.MASTER
    assert master.firmware_version == "7.57"
    assert master.ip_address == "192.168.178.1"
    assert master.first_seen == world.clock.now()
    assert world.credentials.load(credential_ref_for(MASTER_MAC)) == CREDS


def test_register_is_idempotent_and_updates(world: World) -> None:
    first = world.register.execute(BOX_IP, CREDS)
    world.clock.advance(3600)
    world.inspector.devices[0] = DiscoveredDevice(
        ip_address=BOX_IP,
        mac=MASTER_MAC,
        firmware_version="8.00",
        mesh_role=MeshRole.MASTER,
    )
    second = world.register.execute(BOX_IP, CREDS, name="anderer Name")

    assert not second.created
    assert second.network.id == first.network.id
    assert second.network.name == first.network.name
    master = second.devices[0]
    assert master.firmware_version == "8.00"
    assert master.model == "FRITZ!Box 7590 AX"  # unbekannter Wert überschreibt nicht
    assert master.device_type is DeviceType.ROUTER
    assert master.first_seen < master.last_seen
    assert len(world.queries.list_networks()) == 1


def test_register_via_repeater_uses_master_from_mesh(world: World) -> None:
    devices = mesh_devices()
    world.inspector.devices = [devices[1], devices[0]]
    result = world.register.execute(REPEATER_IP, CREDS)
    assert result.network.master_mac == MASTER_MAC.value


def test_register_without_master_mac_fails(world: World) -> None:
    world.inspector.devices = [DiscoveredDevice(ip_address=BOX_IP, model="FRITZ!Box")]
    with pytest.raises(ValidationError, match="MAC-Adresse des Mesh Masters"):
        world.register.execute(BOX_IP, CREDS)
    assert world.queries.list_networks() == []


def test_mac_completed_from_arp_cache(world: World) -> None:
    world.inspector.devices = [DiscoveredDevice(ip_address=BOX_IP, model="FRITZ!Box 7530")]
    world.mac_lookup.table[BOX_IP] = MASTER_MAC
    result = world.register.execute(BOX_IP, CREDS)
    assert result.network.master_mac == MASTER_MAC.value


def test_wrong_password_stores_nothing(world: World) -> None:
    with pytest.raises(DeviceAuthenticationError):
        world.register.execute(BOX_IP, Credentials(username="fmo", password="falsch"))
    assert world.queries.list_networks() == []
    assert world.credentials.load(credential_ref_for(MASTER_MAC)) is None


def test_select_master_requires_devices() -> None:
    with pytest.raises(ValidationError):
        select_master([])


def test_refresh_uses_stored_credentials(world: World) -> None:
    network = world.register.execute(BOX_IP, CREDS).network
    world.inspector.calls.clear()
    world.inspector.devices[1] = DiscoveredDevice(
        ip_address=ipaddress.IPv4Address("192.168.178.21"),
        mac=REPEATER_MAC,
        mesh_role=MeshRole.REPEATER,
    )
    result = world.refresh.execute(network.id)
    address, credentials = world.inspector.calls[0]
    assert address == BOX_IP
    assert credentials == CREDS
    repeater = next(d for d in result.devices if d.mac == REPEATER_MAC.value)
    assert repeater.ip_address == "192.168.178.21"


def test_refresh_without_credentials(world: World) -> None:
    network = world.register.execute(BOX_IP, CREDS).network
    world.credentials.delete(network.credential_ref or "")
    with pytest.raises(ConfigurationError, match="nicht gefunden"):
        world.refresh.execute(network.id)
    with world.uow_factory() as uow:
        uow.networks.set_credential_ref(network.id, None)
    with pytest.raises(ConfigurationError, match="keine Zugangsdaten"):
        world.refresh.execute(network.id)


def test_refresh_without_known_ip(world: World) -> None:
    with world.uow_factory() as uow:
        network = uow.networks.create(name="x", master_mac=MASTER_MAC)
        uow.networks.set_credential_ref(network.id, "network:x")
    world.credentials.save("network:x", CREDS)
    with pytest.raises(ConfigurationError, match="keine IP-Adresse"):
        world.refresh.execute(network.id)


def test_refresh_unknown_network(world: World) -> None:
    with pytest.raises(NotFoundError):
        world.refresh.execute(999)


def test_queries_and_delete(world: World) -> None:
    network = world.register.execute(BOX_IP, CREDS).network
    assert world.queries.get_network(network.id).id == network.id
    assert len(world.queries.list_devices(network.id)) == 2

    world.queries.delete_network(network.id)

    assert world.queries.list_networks() == []
    assert world.credentials.load(credential_ref_for(MASTER_MAC)) is None
    with pytest.raises(NotFoundError):
        world.queries.get_network(network.id)
    with pytest.raises(NotFoundError):
        world.queries.list_devices(network.id)


def test_repository_upsert_unknown_network(database: Database) -> None:
    with pytest.raises(NotFoundError), SqlUnitOfWork(database) as uow:
        uow.networks.upsert_devices(42, [], FixedClock().now())


def test_unit_of_work_outside_context_raises(database: Database) -> None:
    with pytest.raises(RuntimeError, match="nicht geöffnet"):
        _ = SqlUnitOfWork(database).networks
