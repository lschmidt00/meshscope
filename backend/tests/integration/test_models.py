from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from fmo.api.schemas.networks import DeviceRead, MeasurementRead, MeshNetworkRead
from fmo.core.errors import PersistenceError
from fmo.domain.models import DeviceType, MeasurementResolution, MeasurementSubject, MeshRole
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.orm import Device, Measurement, MeshNetwork


def _network(mac: str = "3c:a6:2f:00:00:01") -> MeshNetwork:
    return MeshNetwork(name="  Zuhause ", master_mac=mac)


def test_network_device_measurement_roundtrip(database: Database) -> None:
    with database.session() as session:
        network = _network()
        network.devices.append(
            Device(
                mac="3c-a6-2f-00-00-01",
                ip_address="192.168.178.1",
                model="FRITZ!Box 7590 AX",
                firmware_version="8.02",
                device_type=DeviceType.ROUTER,
                mesh_role=MeshRole.MASTER,
                tr064_available=True,
            )
        )
        session.add(network)
        session.flush()
        session.add(
            Measurement(
                network_id=network.id,
                subject_type=MeasurementSubject.LINK,
                subject_key="3C:A6:2F:00:00:01>3C:A6:2F:00:00:02",
                metric="link.rate_tx_mbps",
                value=866,
                unit="Mbit/s",
            )
        )
        network_id = network.id

    with database.session() as session:
        stored = session.get(MeshNetwork, network_id)
        assert stored is not None
        assert stored.name == "Zuhause"
        assert stored.master_mac == "3C:A6:2F:00:00:01"
        device = stored.devices[0]
        assert device.mac == "3C:A6:2F:00:00:01"
        assert device.mesh_role is MeshRole.MASTER
        assert device.vendor == "AVM"
        assert device.first_seen.tzinfo is UTC
        measurement = session.scalars(select(Measurement)).one()
        assert measurement.value == 866.0
        assert measurement.resolution is MeasurementResolution.RAW


def test_enums_are_stored_as_values(session: Session) -> None:
    network = _network()
    network.devices.append(Device(mac="3c:a6:2f:00:00:02", device_type=DeviceType.POWERLINE))
    session.add(network)
    session.flush()
    raw = session.execute(text("SELECT device_type, mesh_role FROM device")).one()
    assert tuple(raw) == ("powerline", "unknown")


def test_check_constraint_rejects_unknown_enum_value(database: Database) -> None:
    with pytest.raises(PersistenceError), database.session() as session:
        network = _network()
        session.add(network)
        session.flush()
        session.execute(
            text(
                "INSERT INTO device (network_id, mac, vendor, device_type, mesh_role, "
                "tr064_available, first_seen, last_seen, created_at, updated_at) VALUES "
                "(:n, 'AA:AA:AA:AA:AA:AA', 'AVM', 'toaster', 'none', 0, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"n": network.id},
        )


def test_device_mac_unique_per_network(database: Database) -> None:
    with pytest.raises(PersistenceError), database.session() as session:
        network = _network()
        network.devices.extend([Device(mac="3c:a6:2f:00:00:02"), Device(mac="3C-A6-2F-00-00-02")])
        session.add(network)


def test_same_device_mac_allowed_in_different_networks(database: Database) -> None:
    with database.session() as session:
        for master in ("3c:a6:2f:00:00:01", "3c:a6:2f:00:00:09"):
            network = _network(master)
            network.devices.append(Device(mac="3c:a6:2f:00:00:05"))
            session.add(network)
    with database.session() as session:
        assert len(session.scalars(select(Device)).all()) == 2


def test_master_mac_unique(database: Database) -> None:
    with pytest.raises(PersistenceError), database.session() as session:
        session.add_all([_network(), _network("3C:A6:2F:00:00:01")])


def test_deleting_network_cascades(database: Database) -> None:
    with database.session() as session:
        network = _network()
        network.devices.append(Device(mac="3c:a6:2f:00:00:02"))
        session.add(network)
        session.flush()
        session.add(
            Measurement(
                network_id=network.id,
                subject_type=MeasurementSubject.NETWORK,
                subject_key=str(network.id),
                metric="network.client_count",
                value=12,
            )
        )
        network_id = network.id
    with database.session() as session:
        session.execute(text("DELETE FROM mesh_network WHERE id = :id"), {"id": network_id})
    with database.session() as session:
        assert session.scalars(select(Device)).all() == []
        assert session.scalars(select(Measurement)).all() == []


def test_foreign_keys_enforced(database: Database) -> None:
    with pytest.raises(PersistenceError), database.session() as session:
        session.add(Device(network_id=999, mac="3c:a6:2f:00:00:02"))


@pytest.mark.parametrize("bad_mac", ["", "zz:zz:zz:zz:zz:zz", "3c:a6:2f"])
def test_invalid_mac_rejected(bad_mac: str) -> None:
    with pytest.raises(ValueError, match="MAC"):
        Device(mac=bad_mac)


def test_ip_address_normalized_and_validated() -> None:
    assert (
        Device(mac="3c:a6:2f:00:00:02", ip_address=" 192.168.178.20 ").ip_address
        == "192.168.178.20"
    )
    assert Device(mac="3c:a6:2f:00:00:02", ip_address="FE80::1").ip_address == "fe80::1"
    assert Device(mac="3c:a6:2f:00:00:02", ip_address=None).ip_address is None
    with pytest.raises(ValueError, match="does not appear to be an IPv4 or IPv6 address"):
        Device(mac="3c:a6:2f:00:00:02", ip_address="999.1.1.1")


def test_network_name_must_not_be_blank() -> None:
    with pytest.raises(ValueError, match="nicht leer"):
        MeshNetwork(name="   ", master_mac="3c:a6:2f:00:00:01")


@pytest.mark.parametrize("metric", ["rate", "Link.rate", "link.", "link rate", "1link.rate"])
def test_metric_name_validated(metric: str) -> None:
    with pytest.raises(ValueError, match="Metrikname"):
        Measurement(metric=metric)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_measurement_value_must_be_finite(value: float) -> None:
    with pytest.raises(ValueError, match="endlich"):
        Measurement(value=value)


def test_measurement_subject_key_not_blank() -> None:
    with pytest.raises(ValueError, match="subject_key"):
        Measurement(subject_key="  ")


def test_timestamps_normalized_to_utc(session: Session) -> None:
    network = _network()
    session.add(network)
    session.flush()
    cest = timezone(timedelta(hours=2))
    local = datetime(2026, 7, 1, 14, 0, tzinfo=cest)
    session.add(
        Measurement(
            network_id=network.id,
            subject_type=MeasurementSubject.CLIENT,
            subject_key="AA:BB:CC:DD:EE:FF",
            metric="client.signal_dbm",
            value=-61,
            unit="dBm",
            ts=local,
        )
    )
    session.flush()
    session.expire_all()
    stored = session.scalars(select(Measurement)).one()
    assert stored.ts == datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    assert stored.ts.tzinfo is UTC


def test_naive_datetime_rejected(database: Database) -> None:
    with pytest.raises(PersistenceError), database.session() as session:
        network = _network()
        session.add(network)
        session.flush()
        session.add(
            Measurement(
                network_id=network.id,
                subject_type=MeasurementSubject.NETWORK,
                subject_key="1",
                metric="network.client_count",
                value=1,
                ts=datetime(2026, 1, 1),  # noqa: DTZ001
            )
        )


def test_updated_at_changes_on_update(database: Database) -> None:
    with database.session() as session:
        network = _network()
        session.add(network)
        session.flush()
        network_id, created = network.id, network.updated_at
    with database.session() as session:
        stored = session.get(MeshNetwork, network_id)
        assert stored is not None
        stored.name = "Büro"
    with database.session() as session:
        stored = session.get(MeshNetwork, network_id)
        assert stored is not None
        assert stored.updated_at >= created
        assert stored.name == "Büro"


def test_read_schemas_from_orm(session: Session) -> None:
    network = _network()
    network.credential_ref = "fmo/network/1"
    network.devices.append(Device(mac="3c:a6:2f:00:00:02", mesh_role=MeshRole.REPEATER))
    session.add(network)
    session.flush()
    session.add(
        Measurement(
            network_id=network.id,
            subject_type=MeasurementSubject.RADIO,
            subject_key="3C:A6:2F:00:00:02/5GHz",
            metric="radio.client_count",
            value=4,
        )
    )
    session.flush()

    network_read = MeshNetworkRead.model_validate(network)
    assert network_read.has_credentials is True
    assert "credential_ref" not in network_read.model_dump()

    device_read = DeviceRead.model_validate(network.devices[0])
    assert device_read.mesh_role is MeshRole.REPEATER
    assert device_read.mac == "3C:A6:2F:00:00:02"

    measurement_read = MeasurementRead.model_validate(session.scalars(select(Measurement)).one())
    assert measurement_read.metric == "radio.client_count"


def test_repr_contains_identifying_fields() -> None:
    assert "3C:A6:2F:00:00:01" in repr(_network())
    assert "FRITZ!Repeater" in repr(Device(mac="3c:a6:2f:00:00:02", model="FRITZ!Repeater 3000"))
    assert "link.rate_rx_mbps" in repr(Measurement(metric="link.rate_rx_mbps"))
