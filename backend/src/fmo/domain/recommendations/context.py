"""Kontext und Simulation für Empfehlungsregeln."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from fmo.domain.models import (
    HealthHistory,
    HealthScore,
    PlacementAdvice,
    Priority,
    Topology,
    TopologyLink,
    TopologyNode,
    TopologyRadio,
)
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.scorer import HealthScorer

TopologyTransform = Callable[[Topology], Topology]


@dataclass(frozen=True, slots=True)
class RecommendationContext:
    topology: Topology
    health: HealthScore
    placement: tuple[PlacementAdvice, ...]
    history: HealthHistory | None = None
    scorer: HealthScorer = field(default_factory=HealthScorer)

    @property
    def scoring(self) -> ScoringContext:
        return ScoringContext(self.topology, self.history)

    def label(self, uid: str | None) -> str:
        return self.scoring.label(uid) if uid else "Netzwerk"

    def subject_key(self, uid: str) -> str:
        node = self.topology.node(uid)
        return node.mac.value if node is not None and node.mac is not None else uid

    def finding_codes(self) -> set[str]:
        return {f.code for f in self.health.findings}

    def simulate_gain(self, transform: TopologyTransform) -> float:
        """Geschätzte Score-Verbesserung, wenn die Maßnahme umgesetzt wäre (≥ 0)."""
        simulated = self.scorer.score(transform(self.topology), self.history)
        return round(max(0.0, simulated.total - self.health.total), 1)


def priority_for_gain(gain: float | None, default: Priority) -> Priority:
    """Hebt die Priorität bei großem erwartetem Nutzen an."""
    if gain is None:
        return default
    if gain >= 5:  # noqa: PLR2004
        return Priority.HIGH if default.rank > Priority.HIGH.rank else default
    if gain >= 2:  # noqa: PLR2004
        return Priority.MEDIUM if default.rank > Priority.MEDIUM.rank else default
    return default


# --------------------------------------------------------------------------- Transformationen
def map_links(topology: Topology, fn: Callable[[TopologyLink], TopologyLink]) -> Topology:
    return replace(topology, links=tuple(fn(link) for link in topology.links))


def map_nodes(topology: Topology, fn: Callable[[TopologyNode], TopologyNode]) -> Topology:
    return replace(topology, nodes=tuple(fn(node) for node in topology.nodes))


def map_radios(topology: Topology, fn: Callable[[TopologyRadio], TopologyRadio]) -> Topology:
    return replace(topology, radios=tuple(fn(radio) for radio in topology.radios))


def improved_wlan_link(
    link: TopologyLink, *, signal_dbm: int = -65, ratio: float = 0.7
) -> TopologyLink:
    """WLAN-Verbindung, wie sie nach einer Standortkorrektur typischerweise aussieht."""
    return replace(
        link,
        placement_hint=None,
        signal_dbm=signal_dbm,
        cur_rate_rx_mbps=(link.max_rate_rx_mbps or 0) * ratio or link.cur_rate_rx_mbps,
        cur_rate_tx_mbps=(link.max_rate_tx_mbps or 0) * ratio or link.cur_rate_tx_mbps,
    )
