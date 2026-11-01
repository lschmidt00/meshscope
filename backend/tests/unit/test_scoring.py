from __future__ import annotations

import json

import pytest

from fmo.domain.models import (
    Grade,
    HealthCategory,
    HealthHistory,
    Medium,
    NodeKind,
    PlacementHint,
    ScoringWeights,
    Severity,
    WifiBand,
)
from fmo.domain.scoring.components.channel import score_channel
from fmo.domain.scoring.components.interference import score_interference
from fmo.domain.scoring.components.load import score_load
from fmo.domain.scoring.components.roaming import score_roaming
from fmo.domain.scoring.components.signal import backhaul_link_score, score_signal
from fmo.domain.scoring.components.stability import score_stability
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import clamp, mean, ramp, weighted
from fmo.domain.scoring.scorer import HealthScorer
from fmo.domain.topology.builder import build_topology
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from tests.fakes import FIXTURES
from tests.topology_factory import MASTER, link, master, node, radio, repeater, topology


def codes(component: object) -> list[str]:
    return [f.code for f in component.findings]  # type: ignore[attr-defined]


class TestMath:
    @pytest.mark.parametrize(
        ("value", "zero", "full", "expected"),
        [
            (-60, -85, -60, 100.0),
            (-85, -85, -60, 0.0),
            (-72.5, -85, -60, 50.0),
            (-50, -85, -60, 100.0),
            (20, 70, 20, 100.0),
            (45, 70, 20, 50.0),
            (90, 70, 20, 0.0),
            (5, 5, 5, 100.0),
            (4, 5, 5, 0.0),
        ],
    )
    def test_ramp(self, value: float, zero: float, full: float, expected: float) -> None:
        assert ramp(value, zero, full) == expected

    def test_helpers(self) -> None:
        assert clamp(120) == 100
        assert clamp(-3) == 0
        assert mean([None, 50, 100]) == 75
        assert mean([None]) is None
        assert weighted([(100, 0.6), (None, 0.4)]) == 100
        assert weighted([(100, 0.5), (50, 0.5)]) == 75
        assert weighted([(None, 1.0)]) is None
        assert weighted([(80, 0)]) is None


class TestSignal:
    def test_link_scores(self) -> None:
        assert backhaul_link_score(link("l", MASTER, "r", medium=Medium.LAN, signal=None)) == 100
        assert backhaul_link_score(link("l", MASTER, "r", medium=Medium.PLC, cur=225)) == 50
        assert backhaul_link_score(link("l", MASTER, "r", medium=Medium.PLC, cur=None)) is None
        # Signal −72,5 dBm → 50, Ratenquote 0,5 → 50
        assert backhaul_link_score(link("l", MASTER, "r", signal=-72.5, cur=500)) == 50  # type: ignore[arg-type]
        assert backhaul_link_score(link("l", MASTER, "r", signal=None, cur=None)) is None

    def test_best_band_counts_and_weak_band_is_reported(self) -> None:
        rep, uplinks = repeater(
            "r",
            link("l5", MASTER, "r", signal=-82, cur=150, max_rate=1700),
            link("l2", MASTER, "r", band=WifiBand.GHZ_2_4, signal=-60, cur=280, max_rate=288),
        )
        component = score_signal(ScoringContext(topology([master(), rep], uplinks)), 0.25)
        assert component.metrics["backhaul_score"] == 100
        assert component.score == 100  # keine Clients → nur Backhaul
        weak = [f for f in component.findings if f.code == "backhaul_weak_signal"]
        assert len(weak) == 1
        assert weak[0].severity is Severity.INFO  # bestes Band ist gut

    def test_clients_weighted_40_percent(self) -> None:
        rep, uplinks = repeater("r", link("l", MASTER, "r", medium=Medium.LAN, signal=None))
        clients = [node("c1", uplink="lc1"), node("c2", uplink="lc2")]
        client_links = [
            link("lc1", MASTER, "c1", signal=-55),
            link("lc2", MASTER, "c2", signal=-80),
        ]
        component = score_signal(
            ScoringContext(topology([master(), rep, *clients], uplinks + client_links)), 0.25
        )
        assert component.metrics["client_score"] == 50
        assert component.score == 0.6 * 100 + 0.4 * 50
        assert "clients_weak_signal" in codes(component)

    def test_without_data(self) -> None:
        component = score_signal(ScoringContext(topology([master()])), 0.25)
        assert component.score is None
        assert component.coverage == 0.0


class TestChannel:
    def test_utilization(self) -> None:
        t = topology(
            [master()],
            radios=[
                radio(MASTER, utilization=20),
                radio(MASTER, WifiBand.GHZ_2_4, utilization=60),
                radio(MASTER, utilization=None, access_point=False),
            ],
        )
        component = score_channel(ScoringContext(t), 0.15)
        assert component.score == mean([100, 20])
        assert codes(component) == ["channel_busy"]
        assert component.metrics["max_utilization_pct"] == 60

    def test_no_radios(self) -> None:
        assert score_channel(ScoringContext(topology([master()])), 0.15).score is None


class TestInterference:
    def test_noise_width_and_dfs(self) -> None:
        t = topology(
            [master()],
            radios=[
                radio(MASTER, WifiBand.GHZ_2_4, channel=6, width=40, noise=-95),
                radio(MASTER, WifiBand.GHZ_5, channel=100, noise=-80),
                radio("x", WifiBand.GHZ_5, channel=52, noise=None),
            ],
        )
        component = score_interference(ScoringContext(t), 0.15)
        assert component.score == mean([75, 0, 95])
        assert sorted(codes(component)) == ["dfs_channel", "high_noise", "wide_channel_24ghz"]
        assert component.coverage == round(2 / 3, 3)


class TestStability:
    def test_healthy_dual_band_repeater(self) -> None:
        rep, uplinks = repeater(
            "r", link("a", MASTER, "r"), link("b", MASTER, "r", band=WifiBand.GHZ_2_4)
        )
        component = score_stability(ScoringContext(topology([master(), rep], uplinks)), 0.2)
        assert component.score == 100
        assert component.coverage == 0.8  # ohne Verlauf

    def test_too_far_and_no_reserve(self) -> None:
        rep, uplinks = repeater(
            "r",
            link("a", MASTER, "r", placement=PlacementHint.TOO_FAR, signal=-79),
            link("b", MASTER, "r", band=WifiBand.GHZ_2_4, placement=PlacementHint.OK),
        )
        component = score_stability(ScoringContext(topology([master(), rep], uplinks)), 0.2)
        assert component.score == 100 - 10 - 15
        assert codes(component) == ["repeater_too_far"]

    def test_no_stable_uplink(self) -> None:
        rep, uplinks = repeater("r", link("a", MASTER, "r", signal=-85))
        component = score_stability(ScoringContext(topology([master(), rep], uplinks)), 0.2)
        assert component.score == 60
        assert codes(component) == ["no_stable_uplink"]

    def test_lan_needs_no_reserve(self) -> None:
        rep, uplinks = repeater("r", link("a", MASTER, "r", medium=Medium.LAN, signal=None))
        assert score_stability(ScoringContext(topology([master(), rep], uplinks)), 0.2).score == 100

    def test_too_close_chain_and_availability(self) -> None:
        rep1, up1 = repeater(
            "r1", link("a", MASTER, "r1"), link("a2", MASTER, "r1", band=WifiBand.GHZ_2_4)
        )
        rep2, up2 = repeater(
            "r2",
            link("b", "r1", "r2", placement=PlacementHint.TOO_CLOSE, availability=85),
            link("b2", "r1", "r2", band=WifiBand.GHZ_2_4),
            hops=2,
            parent="r1",
        )
        component = score_stability(
            ScoringContext(topology([master(), rep1, rep2], up1 + up2)), 0.2
        )
        # r2: −5 (zu nah) −10 (Kette) −10 (Verfügbarkeit 85 %) = 75; Mittel mit r1 (100)
        assert component.score == 87.5
        assert sorted(codes(component)) == [
            "low_availability",
            "repeater_chain",
            "repeater_too_close",
        ]

    def test_unreachable_repeater(self) -> None:
        lost = node("r", NodeKind.MESH_REPEATER, parent=None, hops=None)
        component = score_stability(ScoringContext(topology([master(), lost])), 0.2)
        assert component.score == 0
        assert component.findings[0].severity is Severity.CRITICAL

    def test_history_penalty_and_no_repeaters(self) -> None:
        t = topology([master()])
        history = HealthHistory(snapshot_count=5, structure_changes=2)
        component = score_stability(ScoringContext(t, history), 0.2)
        assert component.score == 80
        assert component.coverage == 1.0
        assert codes(component) == ["topology_changes"]
        capped = score_stability(ScoringContext(t, HealthHistory(9, 9)), 0.2)
        assert capped.score == 60


class TestLoad:
    def _clients(
        self, count: int, source: str, band: WifiBand = WifiBand.GHZ_5
    ) -> tuple[list, list]:  # type: ignore[type-arg]
        nodes = [
            node(f"{source}-c{i}", uplink=f"{source}-l{i}", parent=source) for i in range(count)
        ]
        links = [link(f"{source}-l{i}", source, f"{source}-c{i}", band=band) for i in range(count)]
        return nodes, links

    def test_crowded_radio_and_imbalance(self) -> None:
        rep, uplinks = repeater("r", link("u", MASTER, "r"))
        busy_nodes, busy_links = self._clients(20, MASTER)
        quiet_nodes, quiet_links = self._clients(1, "r")
        t = topology(
            [master(), rep, *busy_nodes, *quiet_nodes],
            uplinks + busy_links + quiet_links,
            [radio(MASTER), radio("r")],
        )
        component = score_load(ScoringContext(t), 0.15)
        assert component.metrics["max_clients_per_radio"] == 20
        assert component.metrics["max_share_one_ap"] == round(20 / 21, 3)
        assert sorted(codes(component)) == ["clients_unbalanced", "radio_crowded"]
        assert component.score == round(0.6 * 75, 2)  # Funkmodule 50/100, Verteilung 0 Punkte

    def test_single_ap_has_no_balance_part(self) -> None:
        nodes, links = self._clients(8, MASTER)
        t = topology([master(), *nodes], links, [radio(MASTER)])
        component = score_load(ScoringContext(t), 0.15)
        assert component.metrics["max_share_one_ap"] is None
        assert component.score == 100


class TestRoaming:
    def test_sticky_and_band_steering(self) -> None:
        nodes = [
            node("near24", uplink="l1", supports_5ghz=True),
            node("far24", uplink="l2", supports_5ghz=True),
            node("on5", uplink="l3", supports_5ghz=True),
            node("legacy", uplink="l4", supports_5ghz=False),
        ]
        links = [
            link("l1", MASTER, "near24", band=WifiBand.GHZ_2_4, signal=-50),
            link("l2", MASTER, "far24", band=WifiBand.GHZ_2_4, signal=-78),
            link("l3", MASTER, "on5", signal=-60),
            link("l4", MASTER, "legacy", band=WifiBand.GHZ_2_4, signal=-62),
        ]
        component = score_roaming(ScoringContext(topology([master(), *nodes], links)), 0.1)
        assert component.metrics == {
            "sticky_clients": 1,
            "sticky_share": 0.25,
            "capable_5ghz": 3,
            "capable_on_24ghz_good_signal": 1,
        }
        sticky = ramp(0.25, 0.4, 0.05)
        steering = ramp(1 / 3, 0.6, 0.1)
        assert component.score == mean([sticky, steering])
        assert sorted(codes(component)) == ["band_steering", "sticky_clients"]

    def test_without_clients(self) -> None:
        component = score_roaming(ScoringContext(topology([master()])), 0.1)
        assert component.score is None
        assert component.coverage == 0


class TestScorer:
    def test_weights_validation(self) -> None:
        with pytest.raises(ValueError, match="addieren"):
            ScoringWeights(signal=0.5)
        with pytest.raises(ValueError, match="nichtnegativ"):
            ScoringWeights(signal=-0.25, stability=0.7)

    @pytest.mark.parametrize(
        ("score", "grade"),
        [
            (95, Grade.A),
            (90, Grade.A),
            (89.9, Grade.B),
            (75, Grade.B),
            (60, Grade.C),
            (40, Grade.D),
            (39.9, Grade.F),
        ],
    )
    def test_grades(self, score: float, grade: Grade) -> None:
        assert Grade.from_score(score) is grade

    def test_missing_categories_are_renormalized(self) -> None:
        result = HealthScorer().score(topology([master()], radios=[radio(MASTER, utilization=45)]))
        assert result.component(HealthCategory.SIGNAL).score is None
        assert result.component(HealthCategory.ROAMING).score is None
        # Stabilität 100 (0,2), Kanal 50 (0,15), Interferenz 100 (0,15), Last 100 (0,15)
        expected = (100 * 0.2 + 50 * 0.15 + 100 * 0.15 + 100 * 0.15) / 0.65
        assert result.total == round(expected, 1)
        assert result.coverage < 1

    def test_empty_topology(self) -> None:
        result = HealthScorer().score(topology([master()]))
        assert result.total == 100.0  # nur Stabilität bewertbar
        assert result.coverage < 0.5


class TestRealNetwork:
    """Regression: echtes Netz (6690 Cable, 2400, 7490, 1750E; FRITZ!OS 8.25)."""

    @pytest.fixture
    def result(self):  # type: ignore[no-untyped-def]
        raw = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
        return HealthScorer().score(build_topology(parse_mesh_observation(raw)))

    def test_total_and_components(self, result) -> None:  # type: ignore[no-untyped-def]
        assert result.total == 85.0
        assert result.grade is Grade.B
        scores = {c.category: c.score for c in result.components}
        assert scores == {
            HealthCategory.SIGNAL: 83.03,
            HealthCategory.STABILITY: 81.33,
            HealthCategory.CHANNEL: 100.0,
            HealthCategory.INTERFERENCE: 94.17,
            HealthCategory.LOAD: 92.9,
            HealthCategory.ROAMING: 49.03,
        }

    def test_findings(self, result) -> None:  # type: ignore[no-untyped-def]
        warnings = [f for f in result.findings if f.severity is Severity.WARNING]
        assert [f.code for f in warnings] == [
            "repeater_too_far",
            "repeater_too_far",
            "band_steering",
        ]
        assert {f.message.split(":")[0] for f in warnings[:2]} == {
            "FRITZ!Repeater 2400",
            "FRITZ!WLAN Repeater 1750E",
        }
        assert "5 GHz" in warnings[0].message

    def test_history_lowers_stability(self) -> None:
        raw = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
        topology_ = build_topology(parse_mesh_observation(raw))
        stable = HealthScorer().score(
            topology_, HealthHistory(snapshot_count=12, structure_changes=0)
        )
        unstable = HealthScorer().score(
            topology_, HealthHistory(snapshot_count=12, structure_changes=3)
        )
        assert stable.component(HealthCategory.STABILITY).score == 81.33
        assert unstable.component(HealthCategory.STABILITY).score == 51.33
        assert unstable.total < stable.total
