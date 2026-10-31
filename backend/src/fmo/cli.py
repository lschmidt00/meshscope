"""Kommandozeilenwerkzeug ``fmo-discover``: FRITZ!-Geräte finden und auslesen.

Für Diagnose und Tests im eigenen Netz ohne Frontend. Es wird nichts gespeichert.

Beispiele::

    fmo-discover                       # Netzwerk scannen (ohne Zugangsdaten)
    fmo-discover --probe always        # zusätzlich TCP-Scan des eigenen Subnetzes
    fmo-discover --ip 192.168.178.1 --user fmo     # Gerät + Mesh per TR-064 auslesen
    fmo-discover --json                # Ausgabe als JSON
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
from typing import TextIO

from fmo import __version__
from fmo.application.use_cases.discover_devices import (
    DiscoverDevices,
    DiscoveryReport,
    PortProbeMode,
)
from fmo.application.use_cases.networks import InspectDevice
from fmo.composition import Adapters, discovery_options_from
from fmo.core.config import Settings
from fmo.core.errors import AppError
from fmo.core.logging import quiet_third_party_loggers
from fmo.domain.models import Credentials, DiscoveredDevice, parse_lan_address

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

    try:
        if args.ip:
            password = prompt(f"Passwort für {args.ip}: ")
            credentials = Credentials(username=args.user or None, password=password)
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

    if args.json:
        payload = {"devices": [device_to_json(d) for d in devices], "warnings": warnings}
        out.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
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
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
