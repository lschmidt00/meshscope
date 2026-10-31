from __future__ import annotations

import io
import json

from fmo import cli
from fmo.composition import Adapters
from fmo.core.config import Settings
from fmo.domain.models import DeviceType, DiscoveredDevice, MacAddress, MeshRole
from tests.fakes import (
    BOX_IP,
    FakeDescriptions,
    FakeInspector,
    FakeSsdp,
    fake_adapters,
    fixture_description,
    ssdp_response,
)

SETTINGS = Settings(credential_store="memory", discovery_ssdp_timeout_s=0.1)


def _scan_adapters() -> Adapters:
    return fake_adapters(
        ssdp=FakeSsdp([ssdp_response(BOX_IP)]),
        descriptions=FakeDescriptions(
            {BOX_IP: fixture_description("tr64desc_fritzbox_7590ax.xml")}
        ),
    )


def test_scan_prints_table() -> None:
    out = io.StringIO()
    code = cli.main([], adapters=_scan_adapters(), settings=SETTINGS, stdout=out)
    text = out.getvalue()
    assert code == cli.EXIT_OK
    assert "Modell" in text
    assert "Mesh-Rolle" in text
    assert "FRITZ!Box 7590 AX" in text
    assert "7.57" in text
    assert "192.168.178.1" in text
    assert "3C:A6:2F:01:02:AB" in text
    assert "--ip <IP>" in text


def test_scan_json() -> None:
    out = io.StringIO()
    cli.main(
        ["--json", "--probe", "never"], adapters=_scan_adapters(), settings=SETTINGS, stdout=out
    )
    payload = json.loads(out.getvalue())
    assert payload["devices"][0]["mac"] == "3C:A6:2F:01:02:AB"
    assert payload["devices"][0]["mesh_role"] == "unknown"
    assert payload["warnings"] == []


def test_scan_without_results_shows_warnings() -> None:
    out = io.StringIO()
    adapters = fake_adapters(ssdp=FakeSsdp(error=OSError("blockiert")))
    cli.main(["--probe", "never"], adapters=adapters, settings=SETTINGS, stdout=out)
    assert "Keine FRITZ!-Geräte gefunden." in out.getvalue()
    assert "Hinweis: SSDP" in out.getvalue()


def test_inspect_with_password_prompt() -> None:
    inspector = FakeInspector(
        devices=[
            DiscoveredDevice(
                ip_address=BOX_IP,
                mac=MacAddress.parse("3ca62f0102ab"),
                model="FRITZ!Box 7590 AX",
                firmware_version="7.57",
                device_type=DeviceType.ROUTER,
                mesh_role=MeshRole.MASTER,
            )
        ]
    )
    prompts: list[str] = []
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--user", "fmo"],
        adapters=fake_adapters(inspector=inspector),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda text: prompts.append(text) or "richtig",  # type: ignore[func-returns-value]
    )
    assert code == cli.EXIT_OK
    assert prompts == ["Passwort für 192.168.178.1: "]
    assert inspector.calls[0][1].username == "fmo"
    assert "Master" in out.getvalue()
    assert "--ip <IP>" not in out.getvalue()


def test_inspect_errors_return_exit_code(capsys: object) -> None:
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1"],
        adapters=fake_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "falsch",
    )
    assert code == cli.EXIT_ERROR
    code = cli.main(
        ["--ip", "8.8.8.8"],
        adapters=fake_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    assert code == cli.EXIT_ERROR


def test_format_table_with_unknown_values() -> None:
    table = cli.format_table([DiscoveredDevice(ip_address=None)])
    assert table.splitlines()[2].startswith("?")
