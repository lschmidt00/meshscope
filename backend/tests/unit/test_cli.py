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


def _topology_adapters() -> Adapters:
    import json as _json

    from fmo.application.ports.topology import TopologyReading
    from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
    from tests.fakes import FIXTURES, FakeTopologyReader

    raw = _json.loads((FIXTURES / "meshlist_topology.json").read_text(encoding="utf-8"))
    own = DiscoveredDevice(
        ip_address=BOX_IP, mac=MacAddress.parse("60:B5:8D:00:00:01"), mesh_role=MeshRole.MASTER
    )
    reading = TopologyReading(
        observation=parse_mesh_observation(raw), device=own, mesh_available=True
    )
    return fake_adapters(topology=FakeTopologyReader(reading=reading, raw=raw))


def test_topology_tree() -> None:
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--topology"],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    text = out.getvalue()
    assert code == cli.EXIT_OK
    lines = text.splitlines()
    assert lines[0].startswith("FRITZ!Box 6690 Cable  [Mesh Master]")
    assert any(line.startswith("└─ FRITZ!Repeater 2400  [Mesh Repeater]") for line in lines)
    assert any(line.startswith("   └─ FRITZ!WLAN Repeater 1750E") for line in lines)
    assert "WLAN 5 GHz · ↓ 1200/1201 ↑ 866/1201 Mbit/s" in text
    assert "-58 dBm" in text
    assert "Laptop" not in text
    assert "1 Client(s)" in text
    assert "6 AVM-Gerät(e), 3 Client(s), 9 Verbindung(en)" in text


def test_topology_tree_with_clients_and_json() -> None:
    out = io.StringIO()
    cli.main(
        ["--ip", "192.168.178.1", "--topology", "--clients"],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    assert "Laptop  [Client]" in out.getvalue()

    out = io.StringIO()
    cli.main(
        ["--ip", "192.168.178.1", "--topology", "--json"],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    payload = json.loads(out.getvalue())
    assert payload["root_uid"] == "n-box"
    assert len(payload["links"]) == 9


def test_topology_without_mesh_list() -> None:
    from fmo.application.ports.topology import TopologyReading
    from fmo.domain.models import MeshObservation, ObservedNode
    from tests.fakes import FakeTopologyReader

    node = ObservedNode(
        uid="device:x",
        mac=None,
        name=None,
        model="FRITZ!Box 7530",
        manufacturer="AVM",
        firmware_version="8.00",
        mesh_role=MeshRole.UNKNOWN,
        is_meshed=False,
        ip_address=BOX_IP,
    )
    reading = TopologyReading(
        observation=MeshObservation(nodes=(node,), links=()),
        device=DiscoveredDevice(ip_address=BOX_IP),
        mesh_available=False,
    )
    out = io.StringIO()
    cli.main(
        ["--ip", "192.168.178.1", "--topology"],
        adapters=fake_adapters(topology=FakeTopologyReader(reading=reading)),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    assert "keine Mesh-Liste" in out.getvalue()
    assert "FRITZ!Box 7530  [FRITZ!Box (kein Mesh)]" in out.getvalue()


def test_export_mesh_writes_anonymized_file(tmp_path: object) -> None:
    from pathlib import Path

    target = Path(str(tmp_path)) / "mesh.json"
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--export-mesh", str(target)],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    assert code == cli.EXIT_OK
    content = target.read_text(encoding="utf-8")
    assert "Repeater-Flur" not in content
    assert "MeinWLAN" not in content
    assert json.loads(content)["nodes"][0]["device_model"] == "FRITZ!Box 6690 Cable"
    assert "9 Knoten" in out.getvalue()


def test_topology_requires_ip(capsys: object) -> None:
    assert cli.main(["--topology"], adapters=fake_adapters(), settings=SETTINGS) == cli.EXIT_USAGE
    assert cli.main(["--export-mesh", "x.json"], adapters=fake_adapters(), settings=SETTINGS) == (
        cli.EXIT_USAGE
    )


def test_health_output() -> None:
    out = io.StringIO()
    code = cli.main(
        ["--ip", "192.168.178.1", "--health"],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    text = out.getvalue()
    assert code == cli.EXIT_OK
    assert text.startswith("Health-Score: ")
    for label in [
        "Signalqualität",
        "Mesh-Stabilität",
        "Kanalbelegung",
        "Interferenzen",
        "Auslastung",
        "Roaming",
    ]:
        assert label in text
    assert "Befunde:" in text
    assert "Gewicht  25%" in text


def test_health_json_and_missing_data() -> None:
    out = io.StringIO()
    cli.main(
        ["--ip", "192.168.178.1", "--health", "--json"],
        adapters=_topology_adapters(),
        settings=SETTINGS,
        stdout=out,
        password_prompt=lambda _text: "richtig",
    )
    payload = json.loads(out.getvalue())
    assert payload["algorithm_version"] == "1.0.0"
    assert len(payload["components"]) == 6

    from fmo.domain.models import Grade, HealthCategory, HealthScore, ScoreComponent, ScoringWeights

    score = HealthScore(
        total=50.0,
        grade=Grade.D,
        components=(ScoreComponent(HealthCategory.SIGNAL, None, 0.25, "x"),),
        weights=ScoringWeights(),
        coverage=0.1,
    )
    assert "keine Daten" in cli.format_health(score)
