"""Aufbereitung aller Berichtsinhalte aus Topologie, Score, Empfehlungen und Verlauf.

Rein fachlich und ohne I/O – genutzt vom Use Case ``GenerateReport`` (mit Datenbank) und
von der Kommandozeile (direkt aus einer Live-Messung).

**Anonymisierung** (Sicherheitskonzept, Abschnitt 6.1 „PDF enthält MACs/SSIDs“):

* MAC-Adressen entfallen vollständig.
* IPv4-Adressen werden auf das Subnetz gekürzt (``192.168.178.x``), IPv6 entfällt.
* Vom Nutzer vergebene Gerätenamen werden ersetzt: AVM-Geräte durch ihr Modell
  (bei gleichen Modellen nummeriert), Endgeräte durch „Gerät 1“, „Gerät 2“, …
* Der Netzwerkname wird durch „Mesh-Netzwerk“ ersetzt.
* Alle Freitexte (Empfehlungen, Befunde, Standortberatung) werden mit derselben Zuordnung
  bereinigt, damit keine Namen oder Adressen über Beschreibungen durchsickern.
"""

from __future__ import annotations

import ipaddress
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from fmo.domain.models import (
    Grade,
    HealthCategory,
    HealthScore,
    Medium,
    NodeKind,
    PlacementAdvice,
    PlacementVerdict,
    Priority,
    Recommendation,
    RecommendationStatus,
    Severity,
    Topology,
    TopologyLink,
    TopologyNode,
)
from fmo.domain.reporting.model import (
    ClientSummary,
    ComponentLine,
    DeviceLine,
    FindingLine,
    HealthSection,
    PlacementLine,
    RecommendationLine,
    ReportData,
    ReportMeta,
    TrendPoint,
    TrendSection,
)

ANONYMOUS_NETWORK_NAME: Final = "Mesh-Netzwerk"
MAX_FINDINGS: Final = 12
MIN_REPLACE_LENGTH: Final = 3
"""Kürzere Namen werden in Freitexten nicht ersetzt (zu hohe Verwechslungsgefahr)."""

CATEGORY_LABELS: Final = {
    HealthCategory.SIGNAL: "Signalqualität",
    HealthCategory.STABILITY: "Mesh-Stabilität",
    HealthCategory.CHANNEL: "Kanalbelegung",
    HealthCategory.INTERFERENCE: "Interferenzen",
    HealthCategory.LOAD: "Auslastung",
    HealthCategory.ROAMING: "Roaming",
}
GRADE_TEXT: Final = {
    Grade.A: "sehr gut",
    Grade.B: "gut",
    Grade.C: "befriedigend",
    Grade.D: "verbesserungswürdig",
    Grade.F: "kritisch",
}
PRIORITY_LABELS: Final = {
    Priority.CRITICAL: "Kritisch",
    Priority.HIGH: "Hoch",
    Priority.MEDIUM: "Mittel",
    Priority.LOW: "Niedrig",
    Priority.INFO: "Hinweis",
}
SEVERITY_LABELS: Final = {
    Severity.CRITICAL: "Kritisch",
    Severity.WARNING: "Warnung",
    Severity.INFO: "Hinweis",
}
STATUS_LABELS: Final = {
    RecommendationStatus.OPEN: "offen",
    RecommendationStatus.DONE: "erledigt",
    RecommendationStatus.DISMISSED: "verworfen",
    RecommendationStatus.RESOLVED: "automatisch erledigt",
}
VERDICT_LABELS: Final = {
    PlacementVerdict.KEEP: "Standort beibehalten",
    PlacementVerdict.MOVE_CLOSER: "Näher heranstellen",
    PlacementVerdict.MOVE_AWAY: "Weiter weg stellen",
    PlacementVerdict.USE_WIRED: "Per Kabel/Powerline anbinden",
    PlacementVerdict.WIRED: "Kabelgebunden",
}
KIND_LABELS: Final = {
    NodeKind.MESH_MASTER: "Mesh Master",
    NodeKind.MESH_REPEATER: "Mesh Repeater",
    NodeKind.AVM_ROUTER: "FRITZ!Box (ohne Mesh)",
    NodeKind.REPEATER: "Repeater (ohne Mesh)",
    NodeKind.POWERLINE: "Powerline",
    NodeKind.CLIENT: "Gerät",
}
MEDIUM_LABELS: Final = {
    Medium.LAN: "LAN",
    Medium.WLAN: "WLAN",
    Medium.PLC: "Powerline",
    Medium.UNKNOWN: "unbekannt",
}


@dataclass(frozen=True, slots=True)
class ReportInput:
    network_name: str
    topology: Topology
    score: HealthScore
    computed_at: datetime
    generated_at: datetime
    period_start: datetime
    period_end: datetime
    app_version: str
    recommendations: Sequence[tuple[Recommendation, RecommendationStatus]] = ()
    placement: Sequence[PlacementAdvice] = ()
    trend: Sequence[TrendPoint] = ()
    snapshot_count: int = 0
    structure_changes: int = 0


class Anonymizer:
    """Ersetzt identifizierende Angaben; ohne Aktivierung reicht er alles unverändert durch."""

    def __init__(self, topology: Topology, *, enabled: bool) -> None:
        self.enabled = enabled
        self._aliases: dict[str, str] = {}
        replacements: dict[str, str] = {}
        if enabled:
            self._build(topology, replacements)
        keys = sorted(replacements, key=len, reverse=True)
        self._replacements = replacements
        self._pattern = (
            re.compile("|".join(rf"(?<!\w){re.escape(k)}(?!\w)" for k in keys)) if keys else None
        )

    def _build(self, topology: Topology, replacements: dict[str, str]) -> None:
        nodes = [node for node, _ in topology.iter_tree()]
        model_counts = Counter(
            node.model or "AVM-Gerät" for node in nodes if node.kind.is_infrastructure
        )
        model_seen: Counter[str] = Counter()
        client_index = 0
        for node in nodes:
            if node.kind.is_infrastructure:
                model = node.model or "AVM-Gerät"
                model_seen[model] += 1
                alias = f"{model} ({model_seen[model]})" if model_counts[model] > 1 else model
                originals = [node.name]
            else:
                client_index += 1
                alias = f"Gerät {client_index}"
                originals = [node.name, node.model]
            self._aliases[node.uid] = alias
            for original in originals:
                if original and len(original) >= MIN_REPLACE_LENGTH and original != alias:
                    replacements.setdefault(original, alias)
            if node.mac is not None:
                mac = str(node.mac)
                replacements[mac] = "[MAC]"
                replacements[mac.lower()] = "[MAC]"
            if node.ip_address is not None:
                replacements[str(node.ip_address)] = self.ip(node.ip_address)

    def label(self, node: TopologyNode | None) -> str:
        if node is None:
            return "–"
        if self.enabled:
            return self._aliases.get(node.uid, "Gerät")
        return node.model or node.name or node.uid

    def name(self, node: TopologyNode) -> str:
        """Vom Nutzer vergebener Name; anonymisiert identisch mit dem Alias."""
        if self.enabled:
            return self.label(node)
        return node.name or node.model or node.uid

    def network_name(self, name: str) -> str:
        return ANONYMOUS_NETWORK_NAME if self.enabled else name

    def ip(self, address: ipaddress.IPv4Address | ipaddress.IPv6Address | None) -> str:
        if address is None:
            return "–"
        if not self.enabled:
            return str(address)
        if isinstance(address, ipaddress.IPv6Address):
            return "–"
        head = str(address).rsplit(".", 1)[0]
        return f"{head}.x"

    def mac(self, node: TopologyNode) -> str:
        if self.enabled or node.mac is None:
            return "–"
        return str(node.mac)

    def text(self, value: str) -> str:
        if self._pattern is None:
            return value
        return self._pattern.sub(lambda m: self._replacements[m.group(0)], value)


def build_report(data: ReportInput, *, anonymize: bool = False) -> ReportData:
    anon = Anonymizer(data.topology, enabled=anonymize)
    score = data.score
    return ReportData(
        meta=ReportMeta(
            network_name=anon.network_name(data.network_name),
            generated_at=data.generated_at,
            period_start=data.period_start,
            period_end=data.period_end,
            anonymized=anonymize,
            app_version=data.app_version,
            algorithm_version=score.algorithm_version,
            weights_name=score.weights.name,
        ),
        health=HealthSection(
            total=score.total,
            grade=score.grade,
            rating=GRADE_TEXT[score.grade],
            coverage=score.coverage,
            computed_at=data.computed_at,
            components=tuple(
                ComponentLine(
                    category=c.category,
                    label=CATEGORY_LABELS[c.category],
                    score=c.score,
                    weight=c.weight,
                    coverage=c.coverage,
                    explanation=anon.text(c.explanation),
                )
                for c in score.components
            ),
        ),
        trend=TrendSection(
            points=tuple(sorted(data.trend, key=lambda p: p.ts)),
            snapshot_count=data.snapshot_count,
            structure_changes=data.structure_changes,
        ),
        findings=_findings(score, anon),
        devices=_devices(data.topology, anon),
        clients=_clients(data.topology),
        placement=tuple(_placement_line(a, data.topology, anon) for a in data.placement),
        recommendations=_recommendations(data.recommendations, anon),
        closed_counts=_closed_counts(data.recommendations),
    )


def _placement_line(advice: PlacementAdvice, topology: Topology, anon: Anonymizer) -> PlacementLine:
    if anon.enabled:
        device = anon.label(topology.node(advice.node_uid))
        parent = anon.label(topology.node(advice.parent_uid)) if advice.parent_uid else "–"
    else:
        device = advice.node_label
        parent = advice.parent_label or "–"
    return PlacementLine(
        device_label=device,
        parent_label=parent,
        verdict=advice.verdict,
        verdict_label=VERDICT_LABELS[advice.verdict],
        distance_factor=advice.distance_factor,
        explanation=anon.text(advice.explanation),
    )


def _findings(score: HealthScore, anon: Anonymizer) -> tuple[FindingLine, ...]:
    category_of = {f: c.category for c in score.components for f in c.findings}
    relevant = [f for f in score.findings if f.severity is not Severity.INFO]
    return tuple(
        FindingLine(
            severity=f.severity,
            severity_label=SEVERITY_LABELS[f.severity],
            category_label=CATEGORY_LABELS[category_of[f]],
            message=anon.text(f.message),
        )
        for f in relevant[:MAX_FINDINGS]
    )


def link_summary(link: TopologyLink) -> str:
    """Kurzbeschreibung einer Verbindung, z. B. „5 GHz · 866 Mbit/s · −62 dBm“."""
    parts = [link.band.label if link.band else MEDIUM_LABELS[link.medium]]
    rate = link.cur_rate_rx_mbps if link.cur_rate_rx_mbps is not None else link.cur_rate_tx_mbps
    if rate is not None:
        parts.append(f"{round(rate)} Mbit/s")
    if link.signal_dbm is not None:
        parts.append(f"{link.signal_dbm} dBm".replace("-", "−"))
    return " · ".join(parts)


def _devices(topology: Topology, anon: Anonymizer) -> tuple[DeviceLine, ...]:
    lines: list[DeviceLine] = []
    for node, _ in topology.iter_tree():
        if not node.kind.is_infrastructure:
            continue
        uplinks = sorted(
            topology.uplinks_of(node.uid),
            key=lambda link: (link.uid != node.uplink_uid, link.band.value if link.band else ""),
        )
        parent = topology.node(node.parent_uid) if node.parent_uid else None
        clients = sum(1 for child in topology.children(node.uid) if child.kind is NodeKind.CLIENT)
        lines.append(
            DeviceLine(
                label=anon.name(node),
                model=node.model or "–",
                role=KIND_LABELS[node.kind],
                firmware=node.firmware_version or "–",
                ip_address=anon.ip(node.ip_address),
                mac=anon.mac(node),
                parent_label=anon.label(parent) if parent else "–",
                connection=tuple(link_summary(link) for link in uplinks),
                client_count=clients,
            )
        )
    return tuple(lines)


def _clients(topology: Topology) -> ClientSummary:
    clients = topology.clients
    online = [c for c in clients if c.hops is not None]
    counts: Counter[str] = Counter()
    for client in online:
        link = topology.uplink_of(client.uid)
        if link is None:
            counts["unbekannt"] += 1
        elif link.medium is Medium.WLAN and link.band is not None:
            counts[link.band.label] += 1
        else:
            counts[MEDIUM_LABELS[link.medium]] += 1
    return ClientSummary(
        total=len(clients),
        online=len(online),
        by_connection=tuple(sorted(counts.items(), key=lambda item: (-item[1], item[0]))),
    )


def _recommendations(
    items: Sequence[tuple[Recommendation, RecommendationStatus]], anon: Anonymizer
) -> tuple[RecommendationLine, ...]:
    open_items = sorted(
        (r for r, status in items if status is RecommendationStatus.OPEN),
        key=lambda r: (r.priority.rank, -(r.expected_gain_points or 0.0), r.title),
    )
    return tuple(
        RecommendationLine(
            priority=r.priority,
            priority_label=PRIORITY_LABELS[r.priority],
            category_label=CATEGORY_LABELS[r.category],
            title=anon.text(r.title),
            description=anon.text(r.description),
            actions=tuple(anon.text(a) for a in r.actions),
            expected_gain_points=r.expected_gain_points,
        )
        for r in open_items
    )


def _closed_counts(
    items: Sequence[tuple[Recommendation, RecommendationStatus]],
) -> tuple[tuple[str, int], ...]:
    counts: Counter[RecommendationStatus] = Counter(
        status for _, status in items if status is not RecommendationStatus.OPEN
    )
    return tuple(
        (STATUS_LABELS[status], counts[status])
        for status in RecommendationStatus
        if counts.get(status)
    )
