"""Regeln zu Endgeräten, Roaming und Abdeckung (R10–R14)."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import ClassVar

from fmo.domain.models import (
    HealthCategory,
    Priority,
    Recommendation,
    Topology,
    WifiBand,
)
from fmo.domain.recommendations.context import (
    RecommendationContext,
    map_links,
    priority_for_gain,
)
from fmo.domain.scoring.components.load import CROWDED_RADIO, UNBALANCED_SHARE
from fmo.domain.scoring.components.roaming import GOOD_SIGNAL_DBM, STICKY_DBM

MIN_DEVICES_FOR_STEERING = 2
COVERAGE_GAP_SHARE = 0.25
COVERAGE_GAP_MIN_DEVICES = 4
COVERAGE_GAP_DBM = -75


def _names(labels: list[str], limit: int = 5) -> str:
    shown = ", ".join(labels[:limit])
    return f"{shown} …" if len(labels) > limit else shown


class BandSteering:
    """R10: 5-GHz-fähige Geräte mit gutem Signal hängen im 2,4-GHz-Band."""

    rule_id: ClassVar[str] = "R10_band_steering"
    category: ClassVar[HealthCategory] = HealthCategory.ROAMING

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        clients = ctx.scoring.connected_wlan_clients()
        capable = [(n, link) for n, link in clients if n.supports_5ghz]
        affected = [
            (n, link)
            for n, link in capable
            if link.band is WifiBand.GHZ_2_4
            and link.signal_dbm is not None
            and link.signal_dbm >= GOOD_SIGNAL_DBM
        ]
        if len(affected) < MIN_DEVICES_FOR_STEERING:
            return []
        link_ids = {link.uid for _, link in affected}

        def transform(topology: Topology) -> Topology:
            return map_links(
                topology,
                lambda link: replace(link, band=WifiBand.GHZ_5) if link.uid in link_ids else link,
            )

        gain = ctx.simulate_gain(transform)
        labels = [ctx.label(n.uid) for n, _ in affected]
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=priority_for_gain(gain, Priority.MEDIUM),
                category=self.category,
                title="5-GHz-fähige Geräte ins 5-GHz-Band bringen",
                description=f"{len(affected)} von {len(capable)} 5-GHz-fähigen Geräten nutzen "
                "trotz gutem Signal das langsamere und stärker belegte 2,4-GHz-Band.",
                actions=(
                    "Prüfen, ob in der FRITZ!Box die Bandsteuerung (Mesh Steering) aktiv ist "
                    "(unter „WLAN > Funkkanal“ bzw. „WLAN > Mesh“, je nach FRITZ!OS-Version).",
                    "Für 2,4 und 5 GHz denselben WLAN-Namen verwenden, damit die FRITZ!Box die "
                    "Geräte zwischen den Bändern lenken kann.",
                    f"Betroffene Geräte einmal neu mit dem WLAN verbinden: {_names(labels)}.",
                ),
                expected_gain_points=gain,
                evidence={"affected": len(affected), "capable": len(capable)},
            )
        ]


class StickyClients:
    """R11: Geräte mit schwachem Signal wechseln nicht zum näheren Access Point."""

    rule_id: ClassVar[str] = "R11_sticky_clients"
    category: ClassVar[HealthCategory] = HealthCategory.ROAMING

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        ap_nodes = {r.node_uid for r in ctx.topology.access_points()}
        if len(ap_nodes) < 2:  # noqa: PLR2004
            return []
        weak = [
            (n, link)
            for n, link in ctx.scoring.connected_wlan_clients()
            if link.signal_dbm is not None and link.signal_dbm < STICKY_DBM
        ]
        if not weak:
            return []
        link_ids = {link.uid for _, link in weak}

        def transform(topology: Topology) -> Topology:
            return map_links(
                topology,
                lambda link: replace(link, signal_dbm=-65) if link.uid in link_ids else link,
            )

        gain = ctx.simulate_gain(transform)
        labels = [f"{ctx.label(n.uid)} ({link.signal_dbm} dBm)" for n, link in weak]
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=priority_for_gain(gain, Priority.LOW),
                category=self.category,
                title="Geräte mit schwachem Signal neu verbinden",
                description=f"{len(weak)} Gerät(e) halten trotz schwachem Signal an ihrem Access "
                "Point fest, obwohl im Mesh weitere Access Points verfügbar sind "
                "(„Sticky Clients“). Ob ein besserer Access Point erreichbar ist, lässt sich aus "
                "einer Momentaufnahme nicht sicher sagen.",
                actions=(
                    f"WLAN an den betroffenen Geräten kurz aus- und einschalten: {_names(labels)}.",
                    "Gerätesoftware bzw. WLAN-Treiber aktualisieren – ältere Geräte "
                    "unterstützen die Übergabe zwischen Access Points (802.11k/v) oft schlecht.",
                    "Bleibt das Signal schwach, liegt das Gerät außerhalb der guten Abdeckung "
                    "(siehe Empfehlungen zu Repeater-Standorten).",
                ),
                expected_gain_points=gain,
                evidence={"devices": len(weak)},
            )
        ]


class ClientsUnbalanced:
    """R12: Fast alle Geräte hängen an einem Access Point."""

    rule_id: ClassVar[str] = "R12_clients_unbalanced"
    category: ClassVar[HealthCategory] = HealthCategory.LOAD

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        clients = ctx.scoring.connected_wlan_clients()
        per_node = Counter(link.source_uid for _, link in clients)
        if not per_node or len({r.node_uid for r in ctx.topology.access_points()}) < 2:  # noqa: PLR2004
            return []
        busiest, count = per_node.most_common(1)[0]
        share = count / len(clients)
        if share < UNBALANCED_SHARE or len(clients) < 6:  # noqa: PLR2004
            return []
        label = ctx.label(busiest)
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=Priority.LOW,
                category=self.category,
                title=f"Geräte gleichmäßiger verteilen – {round(share * 100)} % an {label}",
                description=f"{count} von {len(clients)} WLAN-Geräten sind mit {label} verbunden; "
                "die übrigen Access Points werden kaum genutzt. Häufig stehen Repeater dann nicht "
                "dort, wo die Geräte sind.",
                actions=(
                    "Repeater in die Nähe der Räume mit vielen Geräten stellen (Wohnzimmer, "
                    "Arbeitszimmer).",
                    "Ortsfeste Geräte mit hohem Datenbedarf (Fernseher, Spielkonsole, PC) "
                    "möglichst per LAN-Kabel anschließen.",
                ),
                subject_key=ctx.subject_key(busiest),
                subject_label=label,
                evidence={"share": round(share, 3), "devices": count},
            )
        ]


class RadioCrowded:
    """R13: Sehr viele Geräte an einem Funkmodul."""

    rule_id: ClassVar[str] = "R13_radio_crowded"
    category: ClassVar[HealthCategory] = HealthCategory.LOAD

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        per_radio = Counter(
            (link.source_uid, link.band) for _, link in ctx.scoring.connected_wlan_clients()
        )
        result: list[Recommendation] = []
        for (uid, band), count in per_radio.items():
            if count < CROWDED_RADIO or band is None:
                continue
            label = ctx.label(uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=Priority.MEDIUM,
                    category=self.category,
                    title=f"{label}: {count} Geräte auf {band.label} entlasten",
                    description="Alle Geräte eines Funkmoduls teilen sich dessen Sendezeit. Bei "
                    "so vielen Geräten steigen Wartezeiten, besonders bei Video und Telefonie.",
                    actions=(
                        "Ortsfeste Geräte per LAN anschließen.",
                        "Einen zusätzlichen Repeater oder Access Point (per LAN) im Bereich mit "
                        "vielen Geräten aufstellen.",
                        "Selten genutzte oder smarte Geräte, die kein schnelles WLAN brauchen, "
                        "ins Gastnetz bzw. auf 2,4 GHz verlagern.",
                    ),
                    subject_key=f"{ctx.subject_key(uid)}/{band.value}",
                    subject_label=label,
                    evidence={"devices": count, "band": band.value},
                )
            )
        return result


class CoverageGap:
    """R14: Viele Geräte mit schwachem Signal → Abdeckungslücke."""

    rule_id: ClassVar[str] = "R14_coverage_gap"
    category: ClassVar[HealthCategory] = HealthCategory.SIGNAL

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        clients = [
            (n, link)
            for n, link in ctx.scoring.connected_wlan_clients()
            if link.signal_dbm is not None
        ]
        weak = [(n, link) for n, link in clients if (link.signal_dbm or 0) < COVERAGE_GAP_DBM]
        if not clients or len(weak) < COVERAGE_GAP_MIN_DEVICES:
            return []
        share = len(weak) / len(clients)
        if share < COVERAGE_GAP_SHARE:
            return []
        per_ap = Counter(ctx.label(link.source_uid) for _, link in weak)
        area = per_ap.most_common(1)[0][0]
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=Priority.MEDIUM,
                category=self.category,
                title="Abdeckungslücke schließen – zusätzlichen Repeater erwägen",
                description=f"{len(weak)} von {len(clients)} WLAN-Geräten haben ein schwaches "
                f"Signal (unter {COVERAGE_GAP_DBM} dBm), die meisten davon an {area}.",
                actions=(
                    f"Einen zusätzlichen FRITZ!Repeater zwischen {area} und den Bereichen mit "
                    "schwachem Empfang aufstellen (ideal per LAN-Brücke).",
                    "Vorher prüfen, ob ein vorhandener Repeater günstiger platziert werden kann.",
                ),
                evidence={"weak_devices": len(weak), "share": round(share, 3)},
            )
        ]
