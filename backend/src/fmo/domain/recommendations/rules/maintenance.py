"""Regeln zu Wartung und Stabilität im Verlauf (R15–R17)."""

from __future__ import annotations

import re
from typing import ClassVar

from fmo.domain.models import HealthCategory, Priority, Recommendation
from fmo.domain.recommendations.context import RecommendationContext
from fmo.domain.scoring.components.stability import AVAILABILITY_TARGET

_VERSION = re.compile(r"^\s*(\d+)\.(\d+)")
LOW_AVAILABILITY_PCT = 90


def parse_version(raw: str | None) -> tuple[int, int] | None:
    match = _VERSION.match(raw or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


class FirmwareBehindMaster:
    """R15: Mesh-Geräte mit deutlich älterem FRITZ!OS als der Master."""

    rule_id: ClassVar[str] = "R15_firmware_behind_master"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        root = ctx.topology.root
        master_version = parse_version(root.firmware_version if root else None)
        if master_version is None:
            return []
        result: list[Recommendation] = []
        for node in ctx.scoring.repeaters():
            version = parse_version(node.firmware_version)
            if version is None or version[0] >= master_version[0]:
                continue
            label = ctx.label(node.uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=Priority.LOW,
                    category=self.category,
                    title=f"FRITZ!OS von {label} prüfen ({node.firmware_version})",
                    description=f"{label} läuft mit FRITZ!OS {node.firmware_version}, der Mesh "
                    f"Master mit {root.firmware_version if root else '?'}. Neuere Versionen "
                    "verbessern oft Mesh-Steuerung und Stabilität. Ältere Modelle erhalten "
                    "teilweise keine Updates mehr – dann ist dies der aktuelle Stand.",
                    actions=(
                        f"In der Oberfläche von {label} unter „System > Update“ nach neuer "
                        "FRITZ!OS-Version suchen (oder über die Mesh-Übersicht der FRITZ!Box).",
                        "Automatische Updates aktivieren, falls verfügbar.",
                    ),
                    subject_key=ctx.subject_key(node.uid),
                    subject_label=label,
                    evidence={
                        "firmware": node.firmware_version,
                        "master_firmware": root.firmware_version if root else None,
                    },
                )
            )
        return result


class LowAvailability:
    """R16: Repeater-Anbindung mit geringer Verfügbarkeit."""

    rule_id: ClassVar[str] = "R16_low_availability"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for node in ctx.scoring.repeaters():
            link = ctx.topology.uplink_of(node.uid)
            if link is None or link.availability_pct is None:
                continue
            if link.availability_pct >= LOW_AVAILABILITY_PCT:
                continue
            label = ctx.label(node.uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=Priority.MEDIUM,
                    category=self.category,
                    title=f"Anbindung von {label} ist unzuverlässig",
                    description=f"Die Verbindung von {label} war nur zu {link.availability_pct} % "
                    f"verfügbar (Ziel: mindestens {AVAILABILITY_TARGET} %). Das äußert sich in "
                    "kurzen Aussetzern für alle Geräte am Repeater.",
                    actions=(
                        "Standort prüfen (siehe Standortempfehlung) und Störquellen entfernen.",
                        "Steckdose wechseln (keine Mehrfachsteckdose mit Überspannungsschutz bei "
                        "Powerline) und Repeater neu starten.",
                    ),
                    subject_key=ctx.subject_key(node.uid),
                    subject_label=label,
                    evidence={"availability_pct": link.availability_pct},
                )
            )
        return result


class TopologyUnstable:
    """R17: Mesh-Struktur wechselt häufig (aus dem Verlauf)."""

    rule_id: ClassVar[str] = "R17_topology_unstable"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        history = ctx.history
        if history is None or history.structure_changes < 2:  # noqa: PLR2004
            return []
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=Priority.HIGH,
                category=self.category,
                title="Mesh-Struktur wechselt häufig",
                description=f"Die Anbindung der Repeater hat sich in den letzten "
                f"{history.window_hours} Stunden {history.structure_changes}× geändert. Ständige "
                "Wechsel bedeuten Verbindungsabbrüche und schwankende Geschwindigkeit.",
                actions=(
                    "Repeater, die laut Standortempfehlung zu weit entfernt sind, zuerst "
                    "umstellen.",
                    "Repeater mit wechselnder Anbindung testweise per LAN/Powerline anbinden.",
                ),
                evidence={
                    "changes": history.structure_changes,
                    "snapshots": history.snapshot_count,
                },
            )
        ]
