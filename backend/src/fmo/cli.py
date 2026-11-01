"""Kommandozeilenwerkzeug ``fmo-discover``: FRITZ!-Geräte finden und auslesen.

Für Diagnose und Tests im eigenen Netz ohne Frontend. Es wird nichts gespeichert.

Beispiele::

    fmo-discover                       # Netzwerk scannen (ohne Zugangsdaten)
    fmo-discover --probe always        # zusätzlich TCP-Scan des eigenen Subnetzes
    fmo-discover --ip 192.168.178.1 --user fmo     # Gerät + Mesh per TR-064 auslesen
    fmo-discover --json                # Ausgabe als JSON
    fmo-discover --ip 192.168.178.1 --user fmo --topology            # Mesh-Baum
    fmo-discover --ip 192.168.178.1 --user fmo --export-mesh m.json  # anonymisierter Export
    fmo-discover --ip 192.168.178.1 --user fmo --health              # Health-Score
    fmo-discover --ip 192.168.178.1 --user fmo --recommendations     # Empfehlungen
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TextIO

from fmo import __version__
from fmo.application.use_cases.discover_devices import (
    DiscoverDevices,
    DiscoveryReport,
    PortProbeMode,
)
from fmo.application.use_cases.networks import InspectDevice
from fmo.application.use_cases.topology import topology_from_reading
from fmo.composition import Adapters, discovery_options_from
from fmo.core.config import Settings
from fmo.core.errors import AppError
from fmo.core.logging import quiet_third_party_loggers
from fmo.domain.models import (
    Credentials,
    DiscoveredDevice,
    HealthCategory,
    HealthScore,
    Medium,
    NodeKind,
    PlacementAdvice,
    PlacementHint,
    PlacementVerdict,
    Priority,
    Recommendation,
    RecommendationStatus,
    Severity,
    Topology,
    TopologyLink,
    TopologyNode,
    parse_lan_address,
)
from fmo.domain.placement.advisor import advise
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.domain.reporting import ReportInput, build_report
from fmo.domain.scoring.scorer import HealthScorer
from fmo.infrastructure.fritz.anonymize import anonymize_mesh_list

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2

_COLUMNS = (
    ("Modell", 26),
    ("Firmware", 9),
    ("IP-Adresse", 16),
    ("MAC-Adresse", 18),
    ("Mesh-Rolle", 10),
    ("Typ", 9),
)
_ROLE_LABELS = {"master": "Master", "repeater": "Repeater", "none": "kein Mesh", "unknown": "?"}
_TYPE_LABELS = {
    "router": "Router",
    "repeater": "Repeater",
    "powerline": "Powerline",
    "unknown": "?",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fmo-discover", description="FRITZ!-Geräte im lokalen Netz finden und auslesen."
    )
    parser.add_argument("--ip", help="Gerät per TR-064 auslesen (erfordert Zugangsdaten)")
    parser.add_argument("--user", help="FRITZ!Box-Benutzername (leer = zuletzt angemeldet)")
    parser.add_argument(
        "--probe",
        choices=[mode.value for mode in PortProbeMode],
        default=PortProbeMode.AUTO.value,
        help="TCP-Scan des Subnetzes: auto (Standard), always, never",
    )
    parser.add_argument(
        "--topology", action="store_true", help="Mesh-Topologie als Baum anzeigen (mit --ip)"
    )
    parser.add_argument(
        "--clients", action="store_true", help="Bei --topology auch Endgeräte einzeln anzeigen"
    )
    parser.add_argument(
        "--health", action="store_true", help="Health-Score des Mesh berechnen (mit --ip)"
    )
    parser.add_argument(
        "--recommendations",
        action="store_true",
        help="Optimierungsempfehlungen und Standortberatung (mit --ip)",
    )
    parser.add_argument(
        "--export-mesh",
        metavar="DATEI",
        help="Mesh-Liste anonymisiert als JSON speichern (mit --ip), z. B. für Fehlerberichte",
    )
    parser.add_argument(
        "--report",
        metavar="DATEI",
        help="PDF-Bericht der aktuellen Messung speichern (mit --ip; ohne Verlauf)",
    )
    parser.add_argument(
        "--anonymize",
        action="store_true",
        help="Bericht anonymisieren (MACs entfernen, IPs kürzen, Namen ersetzen)",
    )
    parser.add_argument("--json", action="store_true", help="Ausgabe als JSON")
    parser.add_argument("--verbose", "-v", action="store_true", help="Diagnose-Logs auf stderr")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def format_table(devices: Sequence[DiscoveredDevice]) -> str:
    header = "  ".join(title.ljust(width) for title, width in _COLUMNS)
    lines = [header, "  ".join("-" * width for _, width in _COLUMNS)]
    for device in devices:
        values = (
            device.model or device.friendly_name or "?",
            device.firmware_version or "?",
            str(device.ip_address) if device.ip_address else "?",
            device.mac.value if device.mac else "?",
            _ROLE_LABELS[device.mesh_role.value],
            _TYPE_LABELS[device.device_type.value],
        )
        lines.append(
            "  ".join(
                value[:width].ljust(width)
                for value, (_, width) in zip(values, _COLUMNS, strict=True)
            )
        )
    return "\n".join(lines)


_KIND_LABELS = {
    NodeKind.MESH_MASTER: "Mesh Master",
    NodeKind.MESH_REPEATER: "Mesh Repeater",
    NodeKind.AVM_ROUTER: "FRITZ!Box (kein Mesh)",
    NodeKind.REPEATER: "Repeater (kein Mesh)",
    NodeKind.POWERLINE: "Powerline",
    NodeKind.CLIENT: "Client",
}
_MEDIUM_LABELS = {
    Medium.LAN: "LAN",
    Medium.WLAN: "WLAN",
    Medium.PLC: "Powerline",
    Medium.UNKNOWN: "?",
}


def _rate(value: float | None) -> str:
    return "?" if value is None else f"{value:.0f}"


_PLACEMENT_LABELS = {
    PlacementHint.OK: "AVM: Standort ok",
    PlacementHint.TOO_FAR: "AVM: zu weit entfernt",
    PlacementHint.TOO_CLOSE: "AVM: zu nah",
}


def _link_text(link: TopologyLink, *, primary: bool) -> str:
    parts = [_MEDIUM_LABELS[link.medium] + (f" {link.band.label}" if link.band else "")]
    if link.cur_rate_rx_mbps is not None or link.max_rate_rx_mbps is not None:
        parts.append(
            f"↓ {_rate(link.cur_rate_rx_mbps)}/{_rate(link.max_rate_rx_mbps)} "
            f"↑ {_rate(link.cur_rate_tx_mbps)}/{_rate(link.max_rate_tx_mbps)} Mbit/s"
        )
    if link.rate_ratio is not None:
        parts.append(f"{link.rate_ratio:.0%} der Maximalrate")
    if link.signal_dbm is not None:
        parts.append(f"{link.signal_dbm} dBm")
    if link.placement_hint is not None:
        parts.append(_PLACEMENT_LABELS[link.placement_hint])
    text = " · ".join(parts)
    return f"{text}  (primär)" if primary else text


def _uplink_lines(topology: Topology, node: TopologyNode) -> list[str]:
    """Alle Uplinks eines Knotens; der primäre zuerst."""
    uplinks = sorted(topology.uplinks_of(node.uid), key=lambda link: link.uid != node.uplink_uid)
    show_primary = len(uplinks) > 1
    return [
        _link_text(link, primary=show_primary and link.uid == node.uplink_uid) for link in uplinks
    ]


def format_tree(topology: Topology, *, show_clients: bool = False) -> str:
    """Stellt die Topologie als Baum dar; Clients werden standardmäßig nur gezählt."""
    lines: list[str] = []
    entries = [
        (node, depth)
        for node, depth in topology.iter_tree()
        if show_clients or node.kind is not NodeKind.CLIENT
    ]
    for node, depth in entries:
        label = node.model or node.name or node.uid
        details = [f"[{_KIND_LABELS[node.kind]}]"]
        if node.ip_address:
            details.append(str(node.ip_address))
        if node.kind is not NodeKind.CLIENT and node.firmware_version:
            details.append(f"FW {node.firmware_version}")
        clients = sum(1 for c in topology.children(node.uid) if c.kind is NodeKind.CLIENT)
        if clients and not show_clients:
            details.append(f"{clients} Client(s)")
        prefix = "" if depth == 0 else "   " * (depth - 1) + "└─ "
        if node.hops is None and node.uid != topology.root_uid:
            prefix = "?? "
            details.append("nicht mit dem Master verbunden")
        lines.append(f"{prefix}{label}  " + "  ".join(details))
        lines.extend("   " * depth + f"   ↳ {text}" for text in _uplink_lines(topology, node))
    return "\n".join(lines)


def topology_to_json(topology: Topology) -> dict[str, object]:
    return {
        "root_uid": topology.root_uid,
        "nodes": [
            {
                "uid": n.uid,
                "model": n.model,
                "name": n.name,
                "mac": n.mac.value if n.mac else None,
                "ip_address": str(n.ip_address) if n.ip_address else None,
                "kind": n.kind.value,
                "parent_uid": n.parent_uid,
                "hops": n.hops,
            }
            for n in topology.nodes
        ],
        "links": [
            {
                "uid": link.uid,
                "source_uid": link.source_uid,
                "target_uid": link.target_uid,
                "medium": link.medium.value,
                "band": link.band.value if link.band else None,
                "rate_rx_mbps": link.cur_rate_rx_mbps,
                "rate_tx_mbps": link.cur_rate_tx_mbps,
                "max_rate_rx_mbps": link.max_rate_rx_mbps,
                "max_rate_tx_mbps": link.max_rate_tx_mbps,
                "signal_dbm": link.signal_dbm,
                "is_uplink": link.is_uplink,
                "is_backhaul": link.is_backhaul,
                "placement_hint": link.placement_hint.value if link.placement_hint else None,
            }
            for link in topology.links
        ],
    }


def device_to_json(device: DiscoveredDevice) -> dict[str, object]:
    return {
        "model": device.model,
        "firmware_version": device.firmware_version,
        "ip_address": str(device.ip_address) if device.ip_address else None,
        "mac": device.mac.value if device.mac else None,
        "mesh_role": device.mesh_role.value,
        "device_type": device.device_type.value,
        "friendly_name": device.friendly_name,
        "serial_number": device.serial_number,
        "sources": sorted(source.value for source in device.sources),
    }


def run_scan(adapters: Adapters, settings: Settings, probe: PortProbeMode) -> DiscoveryReport:
    use_case = DiscoverDevices(
        interfaces=adapters.interfaces,
        ssdp=adapters.ssdp,
        resolver=adapters.resolver,
        prober=adapters.prober,
        descriptions=adapters.descriptions,
        mac_lookup=adapters.mac_lookup,
    )
    options = replace(discovery_options_from(settings), port_probe=probe)
    return asyncio.run(use_case.execute(options))


def run_inspect(adapters: Adapters, ip: str, credentials: Credentials) -> list[DiscoveredDevice]:
    return InspectDevice(adapters.inspector, adapters.mac_lookup).execute(
        parse_lan_address(ip), credentials
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    adapters: Adapters | None = None,
    settings: Settings | None = None,
    stdout: TextIO | None = None,
    password_prompt: Callable[[str], str] | None = None,
) -> int:
    out = stdout or sys.stdout
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )
    quiet_third_party_loggers()
    effective_settings = settings or Settings(credential_store="memory")
    effective_adapters = adapters or Adapters.production(effective_settings)
    prompt = password_prompt or getpass.getpass

    needs_ip = args.topology or args.export_mesh or args.health or args.recommendations
    if (needs_ip or args.report) and not args.ip:
        print(
            "Fehler: --topology, --health, --recommendations, --report und --export-mesh "
            "erfordern --ip.",
            file=sys.stderr,
        )
        return EXIT_USAGE

    try:
        if args.ip:
            password = prompt(f"Passwort für {args.ip}: ")
            credentials = Credentials(username=args.user or None, password=password)
            action = _ip_action(args)
            if action is not None:
                return action(effective_adapters, args, credentials, out)
            devices = run_inspect(effective_adapters, args.ip, credentials)
            warnings: list[str] = []
        else:
            report = run_scan(effective_adapters, effective_settings, PortProbeMode(args.probe))
            devices = list(report.devices)
            warnings = list(report.warnings)
    except AppError as exc:
        print(f"Fehler: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover - interaktiv
        return EXIT_ERROR

    _print_devices(devices, warnings, args, out)
    return EXIT_OK


IpAction = Callable[[Adapters, argparse.Namespace, Credentials, TextIO], int]


def _ip_action(args: argparse.Namespace) -> IpAction | None:
    if args.export_mesh:
        return _export_mesh
    if args.report:
        return _write_report
    if args.recommendations:
        return _show_recommendations
    if args.health:
        return _show_health
    if args.topology:
        return _show_topology
    return None


def _print_devices(
    devices: Sequence[DiscoveredDevice],
    warnings: Sequence[str],
    args: argparse.Namespace,
    out: TextIO,
) -> None:
    if args.json:
        payload = {"devices": [device_to_json(d) for d in devices], "warnings": list(warnings)}
        out.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return
    if devices:
        out.write(format_table(devices) + "\n")
    else:
        out.write("Keine FRITZ!-Geräte gefunden.\n")
    for warning in warnings:
        out.write(f"Hinweis: {warning}\n")
    if not args.ip and devices:
        out.write(
            "\nDie Mesh-Rolle ist ohne Anmeldung unbekannt. Für Details: "
            "fmo-discover --ip <IP> --user <Benutzer>\n"
        )


def _show_topology(
    adapters: Adapters, args: argparse.Namespace, credentials: Credentials, out: TextIO
) -> int:
    reading = adapters.topology.read_topology(parse_lan_address(args.ip), credentials)
    topology = topology_from_reading(reading, root_mac=None)
    if args.json:
        out.write(json.dumps(topology_to_json(topology), ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK
    out.write(format_tree(topology, show_clients=args.clients) + "\n")
    if not reading.mesh_available:
        out.write("\nHinweis: Das Gerät liefert keine Mesh-Liste (kein Mesh Master?).\n")
    counts = topology.count_by_kind()
    out.write(
        f"\n{len(topology.infrastructure)} AVM-Gerät(e), {counts[NodeKind.CLIENT]} Client(s), "
        f"{len(topology.links)} Verbindung(en)\n"
    )
    return EXIT_OK


_CATEGORY_LABELS = {
    HealthCategory.SIGNAL: "Signalqualität",
    HealthCategory.STABILITY: "Mesh-Stabilität",
    HealthCategory.CHANNEL: "Kanalbelegung",
    HealthCategory.INTERFERENCE: "Interferenzen",
    HealthCategory.LOAD: "Auslastung",
    HealthCategory.ROAMING: "Roaming",
}
_SEVERITY_SYMBOLS = {Severity.CRITICAL: "✖", Severity.WARNING: "⚠", Severity.INFO: "ℹ"}


def _bar(score: float, width: int = 20) -> str:
    filled = round(score / 100 * width)
    return "█" * filled + "░" * (width - filled)


def format_health(score: HealthScore) -> str:
    lines = [
        f"Health-Score: {score.total:.1f} / 100  (Note {score.grade.value})  "
        f"· Datenabdeckung {score.coverage:.0%}",
        "",
    ]
    for component in score.components:
        label = _CATEGORY_LABELS[component.category].ljust(16)
        weight = f"{component.weight:.0%}".rjust(4)
        if component.score is None:
            lines.append(f"  {label} {'–':>5}  {'keine Daten'.ljust(20)}  Gewicht {weight}")
        else:
            lines.append(
                f"  {label} {component.score:5.1f}  {_bar(component.score)}  Gewicht {weight}"
            )
    if score.findings:
        lines += ["", "Befunde:"]
        lines += [f"  {_SEVERITY_SYMBOLS[f.severity]} {f.message}" for f in score.findings]
    return "\n".join(lines)


def health_to_json(score: HealthScore) -> dict[str, object]:
    return {
        "total": score.total,
        "grade": score.grade.value,
        "coverage": score.coverage,
        "algorithm_version": score.algorithm_version,
        "components": [
            {
                "category": c.category.value,
                "score": c.score,
                "weight": c.weight,
                "coverage": c.coverage,
                "metrics": c.metrics,
            }
            for c in score.components
        ],
        "findings": [
            {"severity": f.severity.value, "code": f.code, "message": f.message}
            for f in score.findings
        ],
    }


def _show_health(
    adapters: Adapters, args: argparse.Namespace, credentials: Credentials, out: TextIO
) -> int:
    reading = adapters.topology.read_topology(parse_lan_address(args.ip), credentials)
    score = HealthScorer().score(topology_from_reading(reading, root_mac=None))
    if args.json:
        out.write(json.dumps(health_to_json(score), ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(format_health(score) + "\n")
        out.write(
            "\nHinweis: Ohne Verlauf wird die Stabilität nur aus der aktuellen Momentaufnahme "
            "bewertet.\n"
        )
    return EXIT_OK


_PRIORITY_LABELS = {
    Priority.CRITICAL: "KRITISCH",
    Priority.HIGH: "HOCH",
    Priority.MEDIUM: "MITTEL",
    Priority.LOW: "NIEDRIG",
    Priority.INFO: "HINWEIS",
}
_VERDICT_LABELS = {
    PlacementVerdict.KEEP: "Standort beibehalten",
    PlacementVerdict.MOVE_CLOSER: "näher heran",
    PlacementVerdict.MOVE_AWAY: "weiter weg",
    PlacementVerdict.USE_WIRED: "per Kabel/Powerline anbinden",
    PlacementVerdict.WIRED: "kabelgebunden",
}


def format_recommendations(
    score: HealthScore,
    recommendations: Sequence[Recommendation],
    placement: Sequence[PlacementAdvice],
) -> str:
    lines = [f"Health-Score: {score.total:.1f} / 100 (Note {score.grade.value})", ""]
    if placement:
        lines.append("Standortberatung:")
        for advice in placement:
            lines.append(f"  • {advice.node_label}: {_VERDICT_LABELS[advice.verdict]}")
            lines.append(f"    {advice.explanation}")
        lines.append("")
    if not recommendations:
        lines.append("Keine Empfehlungen – das Mesh ist gut eingerichtet.")
        return "\n".join(lines)
    lines.append(f"Empfehlungen ({len(recommendations)}), wichtigste zuerst:")
    for index, rec in enumerate(recommendations, start=1):
        gain = (
            f"  (+{rec.expected_gain_points:.1f} Punkte geschätzt)"
            if rec.expected_gain_points
            else ""
        )
        lines.append("")
        lines.append(f"{index}. [{_PRIORITY_LABELS[rec.priority]}] {rec.title}{gain}")
        lines.append(f"   {rec.description}")
        lines.extend(f"   → {action}" for action in rec.actions)
    return "\n".join(lines)


def _show_recommendations(
    adapters: Adapters, args: argparse.Namespace, credentials: Credentials, out: TextIO
) -> int:
    reading = adapters.topology.read_topology(parse_lan_address(args.ip), credentials)
    topology = topology_from_reading(reading, root_mac=None)
    scorer = HealthScorer()
    score = scorer.score(topology)
    recommendations = RecommendationEngine(scorer=scorer).recommend(topology, score)
    placement = advise(topology)
    if args.json:
        payload = {
            "health": health_to_json(score),
            "placement": [
                {
                    "device": a.node_label,
                    "verdict": a.verdict.value,
                    "distance_factor": a.distance_factor,
                    "explanation": a.explanation,
                }
                for a in placement
            ],
            "recommendations": [
                {
                    "rule_id": r.rule_id,
                    "priority": r.priority.value,
                    "title": r.title,
                    "description": r.description,
                    "actions": list(r.actions),
                    "expected_gain_points": r.expected_gain_points,
                }
                for r in recommendations
            ],
        }
        out.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(format_recommendations(score, recommendations, placement) + "\n")
    return EXIT_OK


def _export_mesh(
    adapters: Adapters, args: argparse.Namespace, credentials: Credentials, out: TextIO
) -> int:
    raw = adapters.topology.read_raw_mesh_list(parse_lan_address(args.ip), credentials)
    anonymized = anonymize_mesh_list(raw)
    target = Path(args.export_mesh)
    target.write_text(json.dumps(anonymized, ensure_ascii=False, indent=2) + "\n", "utf-8")
    nodes = anonymized.get("nodes")
    count = len(nodes) if isinstance(nodes, list) else 0
    out.write(
        f"Anonymisierte Mesh-Liste mit {count} Knoten gespeichert: {target.resolve()}\n"
        "MAC-Adressen, IP-Adressen, Geräte- und Netzwerknamen wurden ersetzt.\n"
    )
    return EXIT_OK


def _write_report(
    adapters: Adapters, args: argparse.Namespace, credentials: Credentials, out: TextIO
) -> int:
    reading = adapters.topology.read_topology(parse_lan_address(args.ip), credentials)
    topology = topology_from_reading(reading, root_mac=None)
    scorer = HealthScorer()
    score = scorer.score(topology)
    recommendations = RecommendationEngine(scorer=scorer).recommend(topology, score)
    now = adapters.clock.now()
    data = build_report(
        ReportInput(
            network_name="Heimnetz",
            topology=topology,
            score=score,
            computed_at=now,
            generated_at=now,
            period_start=now,
            period_end=now,
            app_version=__version__,
            recommendations=[(r, RecommendationStatus.OPEN) for r in recommendations],
            placement=advise(topology),
        ),
        anonymize=args.anonymize,
    )
    target = Path(args.report)
    target.write_bytes(adapters.report_renderer.render(data))
    out.write(
        f"Bericht gespeichert: {target.resolve()}\n"
        f"Health-Score {score.total:.1f} (Note {score.grade.value}), "
        f"{len(recommendations)} Empfehlung(en)"
        f"{', anonymisiert' if args.anonymize else ''}.\n"
        "Hinweis: Ohne gespeicherten Verlauf enthält der Bericht nur die aktuelle Messung; "
        "Berichte mit Verlauf erzeugt die App.\n"
    )
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
