from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from fmo.api.app import API_PREFIX, create_app
from fmo.core.config import Settings
from fmo.core.errors import DeviceUnreachableError
from fmo.domain.models import DeviceType, DiscoveredDevice, MacAddress, MeshRole
from tests.conftest import TEST_TOKEN
from tests.fakes import (
    BOX_IP,
    REPEATER_IP,
    FakeDescriptions,
    FakeInspector,
    FakeSsdp,
    fake_adapters,
    fixture_description,
    ssdp_response,
)

MASTER = DiscoveredDevice(
    ip_address=BOX_IP,
    mac=MacAddress.parse("3C:A6:2F:01:02:AB"),
    model="FRITZ!Box 7590 AX",
    firmware_version="7.57",
    device_type=DeviceType.ROUTER,
    mesh_role=MeshRole.MASTER,
    tr064_available=True,
)
REPEATER = DiscoveredDevice(
    ip_address=REPEATER_IP,
    mac=MacAddress.parse("DC:39:6F:0A:0B:0C"),
    model="FRITZ!Repeater 6000",
    device_type=DeviceType.REPEATER,
    mesh_role=MeshRole.REPEATER,
)
ACCESS = {"ip_address": "192.168.178.1", "username": "fmo", "password": "richtig"}


@pytest.fixture
def inspector() -> FakeInspector:
    return FakeInspector(devices=[MASTER, REPEATER])


@pytest.fixture
def api(settings: Settings, inspector: FakeInspector) -> Iterator[TestClient]:
    adapters = fake_adapters(
        ssdp=FakeSsdp([ssdp_response(BOX_IP), ssdp_response(REPEATER_IP)]),
        descriptions=FakeDescriptions(
            {
                BOX_IP: fixture_description("tr64desc_fritzbox_7590ax.xml"),
                REPEATER_IP: fixture_description("tr64desc_repeater_6000.xml"),
            }
        ),
        inspector=inspector,
    )
    app = create_app(settings, api_token=SecretStr(TEST_TOKEN), adapters=adapters)
    with TestClient(app, headers={"Authorization": f"Bearer {TEST_TOKEN}"}) as client:
        yield client


def _wait_for_job(api: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        body: dict[str, Any] = api.get(f"{API_PREFIX}/jobs/{job_id}").json()
        if body["state"] in {"succeeded", "failed"}:
            return body
        time.sleep(0.02)
    raise AssertionError("Job wurde nicht rechtzeitig fertig")


class TestDiscoveryScan:
    def test_scan_job_lifecycle(self, api: TestClient) -> None:
        assert api.get(f"{API_PREFIX}/discovery/candidates").json()["devices"] == []

        response = api.post(f"{API_PREFIX}/discovery/scans", json={"port_probe": "never"})
        assert response.status_code == 202
        job = response.json()
        assert response.headers["location"] == f"/api/v1/jobs/{job['id']}"
        assert job["kind"] == "discovery"

        finished = _wait_for_job(api, job["id"])
        assert finished["state"] == "succeeded"
        assert finished["progress"] == 1.0
        assert finished["error"] is None
        devices = finished["result"]["devices"]
        assert [d["model"] for d in devices] == ["FRITZ!Box 7590 AX", "FRITZ!Repeater 6000"]
        assert devices[0] == {
            "ip_address": "192.168.178.1",
            "mac": "3C:A6:2F:01:02:AB",
            "model": "FRITZ!Box 7590 AX",
            "friendly_name": "FRITZ!Box 7590 AX",
            "manufacturer": "AVM",
            "firmware_version": "7.57",
            "hardware_version": "256",
            "serial_number": "3CA62F0102AB",
            "device_type": "router",
            "mesh_role": "unknown",
            "tr064_available": True,
            "sources": ["description", "ssdp"],
        }
        assert finished["result"]["interfaces"][0]["network"] == "192.168.178.0/24"

        candidates = api.get(f"{API_PREFIX}/discovery/candidates").json()
        assert candidates["devices"] == devices
        assert candidates["scanned_at"] is not None

    def test_scan_without_body(self, api: TestClient) -> None:
        response = api.post(f"{API_PREFIX}/discovery/scans")
        assert response.status_code == 202
        assert _wait_for_job(api, response.json()["id"])["state"] == "succeeded"

    def test_invalid_scan_option(self, api: TestClient) -> None:
        response = api.post(f"{API_PREFIX}/discovery/scans", json={"port_probe": "sometimes"})
        assert response.status_code == 422

    def test_unknown_job(self, api: TestClient) -> None:
        response = api.get(f"{API_PREFIX}/jobs/nope")
        assert response.status_code == 404
        assert response.json()["details"] == {"job_id": "nope"}

    def test_requires_token(self, api: TestClient) -> None:
        response = api.post(f"{API_PREFIX}/discovery/scans", headers={"Authorization": ""})
        assert response.status_code == 401


class TestInspect:
    def test_inspect_returns_mesh(self, api: TestClient, inspector: FakeInspector) -> None:
        response = api.post(f"{API_PREFIX}/discovery/inspect", json=ACCESS)
        assert response.status_code == 200
        body = response.json()
        assert [(d["model"], d["mesh_role"]) for d in body] == [
            ("FRITZ!Box 7590 AX", "master"),
            ("FRITZ!Repeater 6000", "repeater"),
        ]
        assert str(inspector.calls[0][0]) == "192.168.178.1"

    def test_wrong_password(self, api: TestClient) -> None:
        response = api.post(f"{API_PREFIX}/discovery/inspect", json={**ACCESS, "password": "x"})
        assert response.status_code == 502
        assert response.json()["code"] == "device_authentication_failed"
        assert "richtig" not in response.text

    def test_unreachable(self, api: TestClient, inspector: FakeInspector) -> None:
        inspector.error = DeviceUnreachableError("weg")
        response = api.post(f"{API_PREFIX}/discovery/inspect", json=ACCESS)
        assert response.status_code == 502
        assert response.json()["code"] == "device_unreachable"

    @pytest.mark.parametrize("ip", ["8.8.8.8", "127.0.0.1", "fritz.box"])
    def test_rejects_non_lan_targets(
        self, api: TestClient, inspector: FakeInspector, ip: str
    ) -> None:
        response = api.post(f"{API_PREFIX}/discovery/inspect", json={**ACCESS, "ip_address": ip})
        assert response.status_code == 422
        assert inspector.calls == []

    def test_password_required_and_not_echoed(self, api: TestClient) -> None:
        response = api.post(
            f"{API_PREFIX}/discovery/inspect",
            json={"ip_address": "192.168.178.1", "password": "", "extra": "geheim-xyz"},
        )
        assert response.status_code == 422
        assert "geheim-xyz" not in response.text


class TestNetworks:
    def test_full_lifecycle(self, api: TestClient) -> None:
        created = api.post(f"{API_PREFIX}/networks", json={**ACCESS, "name": "Zuhause"})
        assert created.status_code == 201
        body = created.json()
        network_id = body["network"]["id"]
        assert created.headers["location"] == f"/api/v1/networks/{network_id}"
        assert body["network"]["name"] == "Zuhause"
        assert body["network"]["master_mac"] == "3C:A6:2F:01:02:AB"
        assert body["network"]["has_credentials"] is True
        assert "credential_ref" not in body["network"]
        assert [(d["model"], d["mesh_role"], d["ip_address"]) for d in body["devices"]] == [
            ("FRITZ!Box 7590 AX", "master", "192.168.178.1"),
            ("FRITZ!Repeater 6000", "repeater", "192.168.178.20"),
        ]

        again = api.post(f"{API_PREFIX}/networks", json=ACCESS)
        assert again.status_code == 200
        assert again.json()["network"]["id"] == network_id

        assert [n["id"] for n in api.get(f"{API_PREFIX}/networks").json()] == [network_id]
        assert api.get(f"{API_PREFIX}/networks/{network_id}").json()["name"] == "Zuhause"
        devices = api.get(f"{API_PREFIX}/networks/{network_id}/devices").json()
        assert len(devices) == 2
        refreshed = api.post(f"{API_PREFIX}/networks/{network_id}/devices/refresh")
        assert refreshed.status_code == 200
        assert len(refreshed.json()) == 2

        assert api.delete(f"{API_PREFIX}/networks/{network_id}").status_code == 204
        assert api.get(f"{API_PREFIX}/networks/{network_id}").status_code == 404
        assert api.get(f"{API_PREFIX}/networks").json() == []

    def test_unknown_network(self, api: TestClient) -> None:
        for method, path in [
            ("get", "/networks/99"),
            ("get", "/networks/99/devices"),
            ("post", "/networks/99/devices/refresh"),
            ("delete", "/networks/99"),
        ]:
            response = api.request(method.upper(), f"{API_PREFIX}{path}")
            assert response.status_code == 404, path
            assert response.json()["code"] == "not_found"
