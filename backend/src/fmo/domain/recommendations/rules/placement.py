"""Regeln zu Repeater-Standort und Anbindung (R01–R05)."""

from __future__ import annotations

from dataclasses import replace
from typing import ClassVar

from fmo.domain.models import (
    HealthCategory,
    Medium,
    PlacementHint,
    PlacementVerdict,
    Priority,
    Recommendation,
    Topology,
    TopologyLink,
)
from fmo.domain.recommendations.context import (
    RecommendationContext,
    improved_wlan_link,
    map_links,
    map_nodes,
    priority_for_gain,
)

FAR_MOVE_FACTOR = 0.35
"""Unterhalb dieses Entfernungsfaktors ist der Umzug groß – Kabel als Alternative nennen."""


def _uplink_of(link: TopologyLink, uid: str) -> bool:
    return link.is_uplink and link.target_uid == uid


class RepeaterMoveCloser:
    """R01: Repeater steht für ein Band zu weit entfernt → näher heran."""

    rule_id: ClassVar[str] = "R01_repeater_move_closer"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for advice in ctx.placement:
            if advice.verdict is not PlacementVerdict.MOVE_CLOSER:
                continue
            uid = advice.node_uid

            def transform(topology: Topology, uid: str = uid) -> Topology:
                return map_links(
                    topology,
                    lambda link: (
                        improved_wlan_link(link)
                        if _uplink_of(link, uid) and link.placement_hint is PlacementHint.TOO_FAR
                        else link
                    ),
                )

            gain = ctx.simulate_gain(transform)
            weak = [b for b in advice.bands if b.verdict is PlacementVerdict.MOVE_CLOSER]
            evidence: dict[str, str | int | float | None] = {
                f"signal_{b.band.value}_dbm": b.signal_dbm for b in advice.bands
            }
            evidence["distance_factor"] = advice.distance_factor
            actions = [
                f"{advice.node_label} näher an {advice.parent_label or 'den Master'} stellen"
                + (
                    f" – Richtwert: etwa {round(advice.distance_factor * 100)} % der heutigen "
                    "Entfernung bzw. eine Wand oder Decke weniger dazwischen."
                    if advice.distance_factor is not None
                    else "."
                ),
                "Ideal ist ein Platz etwa auf halber Strecke zwischen FRITZ!Box und dem Bereich "
                "mit schwachem WLAN, frei stehend und nicht im Schrank oder auf dem Boden.",
                "Nach dem Umstellen einige Minuten warten und die Analyse erneut ausführen – die "
                "FRITZ!Box bewertet den Standort dann neu.",
            ]
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=priority_for_gain(gain, Priority.MEDIUM),
                    category=self.category,
                    title=f"{advice.node_label} näher an die FRITZ!Box stellen",
                    description=advice.explanation,
                    actions=tuple(actions),
                    subject_key=ctx.subject_key(uid),
                    subject_label=advice.node_label,
                    expected_gain_points=gain,
                    evidence={**evidence, "bands_too_far": ", ".join(b.band.label for b in weak)},
                )
            )
        return result


class RepeaterUseWired:
    """R02: Funk-Backhaul unzureichend → LAN-Kabel oder Powerline (LAN-Brücke)."""

    rule_id: ClassVar[str] = "R02_repeater_use_wired"
    category: ClassVar[HealthCategory] = HealthCategory.SIGNAL

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for advice in ctx.placement:
            big_move = (
                advice.verdict is PlacementVerdict.MOVE_CLOSER
                and advice.distance_factor is not None
                and advice.distance_factor < FAR_MOVE_FACTOR
            )
            if advice.verdict is not PlacementVerdict.USE_WIRED and not big_move:
                continue
            uid = advice.node_uid

            def transform(topology: Topology, uid: str = uid) -> Topology:
                return map_links(
                    topology,
                    lambda link: (
                        replace(
                            link,
                            medium=Medium.LAN,
                            band=None,
                            signal_dbm=None,
                            placement_hint=None,
                            cur_rate_rx_mbps=1000.0,
                            cur_rate_tx_mbps=1000.0,
                            max_rate_rx_mbps=1000.0,
                            max_rate_tx_mbps=1000.0,
                        )
                        if _uplink_of(link, uid)
                        else link
                    ),
                )

            gain = ctx.simulate_gain(transform)
            default = (
                Priority.HIGH if advice.verdict is PlacementVerdict.USE_WIRED else Priority.LOW
            )
            reason = (
                advice.explanation
                if advice.verdict is PlacementVerdict.USE_WIRED
                else f"{advice.node_label} müsste für eine gute Funkanbindung sehr viel näher an "
                f"{advice.parent_label or 'den Master'} rücken (auf etwa "
                f"{round((advice.distance_factor or 0) * 100)} % der Entfernung). Wenn der "
                "Repeater seinen heutigen Bereich weiter versorgen soll, ist eine Kabel- oder "
                "Powerline-Anbindung die bessere Lösung."
            )
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=priority_for_gain(gain, default),
                    category=self.category,
                    title=f"{advice.node_label} per LAN-Kabel oder Powerline anbinden",
                    description=reason,
                    actions=(
                        f"{advice.node_label} per Netzwerkkabel mit der FRITZ!Box (oder einem "
                        "Switch dahinter) verbinden; alternativ ein Powerline-Adapterpaar nutzen.",
                        "In der Oberfläche des Repeaters als Zugangsart „LAN-Brücke“ wählen "
                        "(Bezeichnung je nach Modell/FRITZ!OS).",
                        "Der Repeater bleibt im Mesh; sein WLAN erreicht dann die volle "
                        "Geschwindigkeit, unabhängig von der Funkstrecke zur FRITZ!Box.",
                    ),
                    subject_key=ctx.subject_key(uid),
                    subject_label=advice.node_label,
                    expected_gain_points=gain,
                    evidence={
                        "verdict": advice.verdict.value,
                        "distance_factor": advice.distance_factor,
                    },
                )
            )
        return result


class RepeaterMoveAway:
    """R03: Repeater steht unnötig nah → weiter weg, mehr Fläche."""

    rule_id: ClassVar[str] = "R03_repeater_move_away"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for advice in ctx.placement:
            if advice.verdict is not PlacementVerdict.MOVE_AWAY:
                continue
            uid = advice.node_uid

            def transform(topology: Topology, uid: str = uid) -> Topology:
                return map_links(
                    topology,
                    lambda link: (
                        replace(link, placement_hint=PlacementHint.OK)
                        if _uplink_of(link, uid)
                        else link
                    ),
                )

            gain = ctx.simulate_gain(transform)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=Priority.LOW,
                    category=self.category,
                    title=f"{advice.node_label} weiter entfernt aufstellen",
                    description=advice.explanation,
                    actions=(
                        f"{advice.node_label} schrittweise weiter von "
                        f"{advice.parent_label or 'der FRITZ!Box'} weg, in Richtung der Räume "
                        "mit schwachem WLAN, aufstellen.",
                        "Nach jedem Schritt die Analyse wiederholen; der Standort ist gut, solange "
                        "die FRITZ!Box ihn als „ok“ bewertet.",
                    ),
                    subject_key=ctx.subject_key(uid),
                    subject_label=advice.node_label,
                    expected_gain_points=gain,
                    evidence={"distance_factor": advice.distance_factor},
                )
            )
        return result


class RepeaterChain:
    """R04: Repeater hängt hinter einem anderen Repeater (Kette)."""

    rule_id: ClassVar[str] = "R04_repeater_chain"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        root = ctx.topology.root_uid
        for node in ctx.scoring.repeaters():
            if node.hops is None or node.hops < 2 or root is None:  # noqa: PLR2004
                continue

            def transform(topology: Topology, uid: str = node.uid) -> Topology:
                return map_nodes(
                    topology,
                    lambda n: replace(n, hops=1, parent_uid=root) if n.uid == uid else n,
                )

            gain = ctx.simulate_gain(transform)
            parent = ctx.label(node.parent_uid)
            label = ctx.label(node.uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=priority_for_gain(gain, Priority.MEDIUM),
                    category=self.category,
                    title=f"{label} direkt mit der FRITZ!Box verbinden",
                    description=f"{label} ist über {parent} angebunden. Bei Funk-Backhaul teilt "
                    "jeder zusätzliche Repeater die verfügbare Bandbreite.",
                    actions=(
                        f"{label} so aufstellen, dass er die FRITZ!Box direkt empfängt, oder "
                        "per LAN/Powerline anbinden.",
                        f"Alternativ {parent} per Kabel anbinden – dann profitieren beide.",
                    ),
                    subject_key=ctx.subject_key(node.uid),
                    subject_label=label,
                    expected_gain_points=gain,
                    evidence={"hops": node.hops, "via": parent},
                )
            )
        return result


class NodeUnreachable:
    """R05: AVM-Gerät ist nicht mit dem Mesh Master verbunden."""

    rule_id: ClassVar[str] = "R05_node_unreachable"
    category: ClassVar[HealthCategory] = HealthCategory.STABILITY

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for node in ctx.scoring.repeaters():
            if node.hops is not None:
                continue
            label = ctx.label(node.uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=Priority.CRITICAL,
                    category=self.category,
                    title=f"{label} ist nicht mit dem Mesh verbunden",
                    description=f"{label} ist der FRITZ!Box bekannt, hat aber aktuell keine "
                    "Verbindung zum Mesh. Geräte in seinem Bereich haben schlechten oder keinen "
                    "Empfang.",
                    actions=(
                        "Stromversorgung und Leuchtanzeigen des Geräts prüfen, ggf. neu starten.",
                        "Gerät für die Einrichtung näher an die FRITZ!Box stellen.",
                        "Falls es dauerhaft getrennt bleibt: per WPS bzw. Connect-Taste erneut "
                        "mit der FRITZ!Box verbinden (Mesh-Kopplung).",
                    ),
                    subject_key=ctx.subject_key(node.uid),
                    subject_label=label,
                )
            )
        return result
