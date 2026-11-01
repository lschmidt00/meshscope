from __future__ import annotations

import json
from dataclasses import replace
from typing import ClassVar

import pytest

from fmo.domain.models import (
    HealthCategory,
    HealthHistory,
    NodeKind,
    PlacementHint,
    Priority,
    Recommendation,
    Topology,
    TopologyNode,
    WifiBand,
)
from fmo.domain.placement.advisor import advise
from fmo.domain.recommendations.context import RecommendationContext, priority_for_gain
from fmo.domain.recommendations.engine import DEFAULT_RULES, RecommendationEngine
from fmo.domain.recommendations.rules.clients import (
    BandSteering,
    ClientsUnbalanced,
    CoverageGap,
    RadioCrowded,
    StickyClients,
)
from fmo.domain.recommendations.rules.maintenance import (
    FirmwareBehindMaster,
    LowAvailability,
    TopologyUnstable,
    parse_version,
)
from fmo.domain.recommendations.rules.placement import (
    NodeUnreachable,
    RepeaterChain,
    RepeaterMoveAway,
    RepeaterMoveCloser,
    RepeaterUseWired,
)
from fmo.domain.recommendations.rules.radio import (
    ChannelBusy,
    DfsChannelNotice,
    HighNoise,
    WideChannel24,
)
from fmo.domain.scoring.scorer import HealthScorer
from fmo.domain.topology.builder import build_topology
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from tests.fakes import FIXTURES
from tests.topology_factory import MASTER, link, master, node, radio, repeater, topology


def ctx_for(t: Topology, history: HealthHistory | None = None) -> RecommendationContext:
    scorer = HealthScorer()
    return RecommendationContext(
        topology=t,
        health=scorer.score(t, history),
        placement=tuple(advise(t)),
        history=history,
        scorer=scorer,
    )


def healthy() -> Topology:
    rep, uplinks = repeater(
        "r", link("u5", MASTER, "r"), link("u2", MASTER, "r", band=WifiBand.GHZ_2_4)
    )
    return topology(
        [master(), rep],
        uplinks,
        [radio(MASTER), radio(MASTER, WifiBand.GHZ_2_4, channel=1, width=20), radio("r")],
    )


def clients(count: int, source: str = MASTER, **kwargs: object) -> tuple[list[TopologyNode], list]:  # type: ignore[type-arg]
    supports = kwargs.pop("supports_5ghz", None)
    nodes = [
        node(f"{source}c{i}", uplink=f"{source}l{i}", parent=source, supports_5ghz=supports)  # type: ignore[arg-type]
        for i in range(count)
    ]
    links = [link(f"{source}l{i}", source, f"{source}c{i}", **kwargs) for i in range(count)]  # type: ignore[arg-type]
    return nodes, links


def extend(t: Topology, nodes: list[TopologyNode], links: list) -> Topology:  # type: ignore[type-arg]
    return replace(t, nodes=t.nodes + tuple(nodes), links=t.links + tuple(links))


@pytest.mark.parametrize("rule", DEFAULT_RULES, ids=lambda r: r.rule_id)
def test_healthy_network_triggers_no_rule(rule: object) -> None:
    assert rule.evaluate(ctx_for(healthy())) == []  # type: ignore[attr-defined]


def test_at_least_ten_rules_with_unique_ids() -> None:
    ids = [r.rule_id for r in DEFAULT_RULES]
    assert len(ids) >= 10
    assert len(set(ids)) == len(ids)


def test_priority_for_gain() -> None:
    assert priority_for_gain(None, Priority.LOW) is Priority.LOW
    assert priority_for_gain(6, Priority.LOW) is Priority.HIGH
    assert priority_for_gain(6, Priority.CRITICAL) is Priority.CRITICAL
    assert priority_for_gain(3, Priority.LOW) is Priority.MEDIUM
    assert priority_for_gain(3, Priority.HIGH) is Priority.HIGH
    assert priority_for_gain(1, Priority.INFO) is Priority.INFO


class TestPlacementRules:
    def test_r01_move_closer_with_gain(self) -> None:
        rep, uplinks = repeater(
            "r",
            link(
                "a",
                MASTER,
                "r",
                placement=PlacementHint.TOO_FAR,
                signal=-79,
                cur=150,
                max_rate=1700,
            ),
            link("b", MASTER, "r", band=WifiBand.GHZ_2_4, signal=-60),
        )
        recs = RepeaterMoveCloser().evaluate(ctx_for(topology([master(), rep], uplinks)))
        assert len(recs) == 1
        rec = recs[0]
        assert rec.rule_id == "R01_repeater_move_closer"
        assert (rec.expected_gain_points or 0) > 0
        assert rec.evidence["distance_factor"] == 0.4
        assert rec.evidence["bands_too_far"] == "5 GHz"
        assert rec.fingerprint == "R01_repeater_move_closer:r"

    def test_r02_wired_for_hopeless_or_big_move(self) -> None:
        rep, uplinks = repeater(
            "r", link("a", MASTER, "r", placement=PlacementHint.TOO_FAR, signal=-84)
        )
        rec = RepeaterUseWired().evaluate(ctx_for(topology([master(), rep], uplinks)))[0]
        assert rec.priority in {Priority.HIGH, Priority.CRITICAL}
        assert (rec.expected_gain_points or 0) > 0
        rep, uplinks = repeater(
            "r",
            link("a", MASTER, "r", placement=PlacementHint.TOO_FAR, signal=-83),
            link("b", MASTER, "r", band=WifiBand.GHZ_2_4, signal=-62),
        )
        big = RepeaterUseWired().evaluate(ctx_for(topology([master(), rep], uplinks)))
        assert len(big) == 1
        assert "29 %" in big[0].description

    def test_r03_move_away(self) -> None:
        rep, uplinks = repeater(
            "r", link("a", MASTER, "r", placement=PlacementHint.TOO_CLOSE, signal=-45)
        )
        rec = RepeaterMoveAway().evaluate(ctx_for(topology([master(), rep], uplinks)))[0]
        assert rec.priority is Priority.LOW
        assert (rec.expected_gain_points or 0) > 0  # „zu nah“ entfällt in der Simulation

    def test_r04_chain(self) -> None:
        r1, up1 = repeater(
            "r1", link("a", MASTER, "r1"), link("a2", MASTER, "r1", band=WifiBand.GHZ_2_4)
        )
        r2, up2 = repeater(
            "r2",
            link("b", "r1", "r2"),
            link("b2", "r1", "r2", band=WifiBand.GHZ_2_4),
            hops=2,
            parent="r1",
        )
        recs = RepeaterChain().evaluate(ctx_for(topology([master(), r1, r2], up1 + up2)))
        assert [r.subject_key for r in recs] == ["r2"]
        assert recs[0].evidence == {"hops": 2, "via": "r1"}
        assert (recs[0].expected_gain_points or 0) > 0

    def test_r05_unreachable(self) -> None:
        lost = node("x", NodeKind.MESH_REPEATER, parent=None, hops=None)
        rec = NodeUnreachable().evaluate(ctx_for(topology([master(), lost])))[0]
        assert rec.priority is Priority.CRITICAL


class TestRadioRules:
    def test_r06_channel_busy_per_band(self) -> None:
        t = topology(
            [master()],
            radios=[
                radio(MASTER, utilization=65),
                radio(MASTER, WifiBand.GHZ_2_4, channel=6, width=20, utilization=55),
            ],
        )
        recs = ChannelBusy().evaluate(ctx_for(t))
        assert [r.evidence["band"] for r in recs] == ["2.4GHz", "5GHz"]
        assert all((r.expected_gain_points or 0) > 0 for r in recs)
        assert "1, 6 oder 11" in recs[0].actions[1]

    def test_r07_wide_channel(self) -> None:
        t = topology([master()], radios=[radio(MASTER, WifiBand.GHZ_2_4, channel=6, width=40)])
        rec = WideChannel24().evaluate(ctx_for(t))[0]
        assert rec.evidence == {"radios": 1, "width_mhz": 40}
        assert (rec.expected_gain_points or 0) > 0

    def test_r08_high_noise(self) -> None:
        t = topology([master()], radios=[radio(MASTER, noise=-78)])
        rec = HighNoise().evaluate(ctx_for(t))[0]
        assert rec.subject_key == MASTER
        assert (rec.expected_gain_points or 0) > 0

    def test_r09_dfs(self) -> None:
        t = topology([master()], radios=[radio(MASTER, channel=100), radio("r", channel=100)])
        recs = DfsChannelNotice().evaluate(ctx_for(t))
        assert len(recs) == 1
        assert recs[0].priority is Priority.INFO


class TestClientRules:
    def test_r10_band_steering(self) -> None:
        nodes, links = clients(3, band=WifiBand.GHZ_2_4, signal=-55, supports_5ghz=True)
        far_nodes, far_links = clients(
            1, "r", band=WifiBand.GHZ_2_4, signal=-75, supports_5ghz=True
        )
        rec = BandSteering().evaluate(
            ctx_for(extend(healthy(), nodes + far_nodes, links + far_links))
        )[0]
        assert rec.evidence == {"affected": 3, "capable": 4}
        assert (rec.expected_gain_points or 0) > 0
        single_nodes, single_links = clients(
            1, band=WifiBand.GHZ_2_4, signal=-55, supports_5ghz=True
        )
        assert BandSteering().evaluate(ctx_for(extend(healthy(), single_nodes, single_links))) == []

    def test_r11_sticky_needs_two_access_points(self) -> None:
        nodes, links = clients(2, signal=-78)
        assert StickyClients().evaluate(ctx_for(extend(healthy(), nodes, links)))[0].evidence == {
            "devices": 2
        }
        single_ap = topology([master(), *nodes], links, [radio(MASTER)])
        assert StickyClients().evaluate(ctx_for(single_ap)) == []

    def test_r12_unbalanced(self) -> None:
        nodes, links = clients(8)
        other_nodes, other_links = clients(1, "r")
        rec = ClientsUnbalanced().evaluate(
            ctx_for(extend(healthy(), nodes + other_nodes, links + other_links))
        )[0]
        assert rec.subject_key == MASTER
        assert rec.evidence["devices"] == 8

    def test_r13_crowded(self) -> None:
        nodes, links = clients(22)
        rec = RadioCrowded().evaluate(ctx_for(extend(healthy(), nodes, links)))[0]
        assert rec.subject_key == f"{MASTER}/5GHz"
        assert rec.evidence == {"devices": 22, "band": "5GHz"}

    def test_r14_coverage_gap(self) -> None:
        weak_nodes, weak_links = clients(4, "r", signal=-80)
        ok_nodes, ok_links = clients(4, signal=-60)
        rec = CoverageGap().evaluate(
            ctx_for(extend(healthy(), weak_nodes + ok_nodes, weak_links + ok_links))
        )[0]
        assert rec.evidence == {"weak_devices": 4, "share": 0.5}
        assert "r" in rec.description


class TestMaintenanceRules:
    def _with_firmware(self, master_fw: str, repeater_fw: str) -> Topology:
        t = healthy()
        return replace(
            t,
            nodes=tuple(
                replace(n, firmware_version=master_fw if n.uid == MASTER else repeater_fw)
                for n in t.nodes
            ),
        )

    def test_r15_firmware(self) -> None:
        recs = FirmwareBehindMaster().evaluate(ctx_for(self._with_firmware("8.25", "7.32")))
        assert recs[0].evidence == {"firmware": "7.32", "master_firmware": "8.25"}
        assert FirmwareBehindMaster().evaluate(ctx_for(self._with_firmware("8.25", "8.03"))) == []
        assert FirmwareBehindMaster().evaluate(ctx_for(self._with_firmware("?", "7.32"))) == []
        assert parse_version("07.62") == (7, 62)
        assert parse_version(None) is None

    def test_r16_low_availability(self) -> None:
        rep, uplinks = repeater(
            "r",
            link("a", MASTER, "r", availability=80),
            link("b", MASTER, "r", band=WifiBand.GHZ_2_4),
        )
        rec = LowAvailability().evaluate(ctx_for(topology([master(), rep], uplinks)))[0]
        assert rec.evidence == {"availability_pct": 80}

    def test_r17_unstable(self) -> None:
        assert TopologyUnstable().evaluate(ctx_for(healthy(), HealthHistory(10, 1))) == []
        rec = TopologyUnstable().evaluate(ctx_for(healthy(), HealthHistory(10, 3)))[0]
        assert rec.priority is Priority.HIGH


class TestEngine:
    def test_sorting_and_deduplication(self) -> None:
        class Duplicate:
            rule_id: ClassVar[str] = "X"
            category: ClassVar[HealthCategory] = RepeaterMoveCloser.category

            def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
                base = Recommendation(
                    rule_id="X",
                    priority=Priority.LOW,
                    category=self.category,
                    title="t",
                    description="d",
                    actions=(),
                    subject_key="s",
                )
                return [
                    base,
                    replace(base, title="zweiter"),
                    replace(base, subject_key="z", priority=Priority.HIGH),
                ]

        engine = RecommendationEngine(rules=[Duplicate(), NodeUnreachable()])
        lost = node("x", NodeKind.MESH_REPEATER, parent=None, hops=None)
        t = topology([master(), lost])
        result = engine.recommend(t, HealthScorer().score(t))
        assert [(r.rule_id, r.subject_key) for r in result] == [
            ("R05_node_unreachable", "x"),
            ("X", "z"),
            ("X", "s"),
        ]
        assert result[2].title == "t"

    def test_real_network(self) -> None:
        raw = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
        t = build_topology(parse_mesh_observation(raw))
        result = RecommendationEngine().recommend(t, HealthScorer().score(t))
        assert [r.rule_id for r in result] == [
            "R10_band_steering",
            "R02_repeater_use_wired",
            "R01_repeater_move_closer",
            "R01_repeater_move_closer",
            "R11_sticky_clients",
            "R15_firmware_behind_master",
            "R15_firmware_behind_master",
            "R09_dfs_channel",
        ]
        labels = {r.subject_label for r in result if r.rule_id == "R01_repeater_move_closer"}
        assert labels == {"FRITZ!Repeater 2400", "FRITZ!WLAN Repeater 1750E"}
        assert all(
            r.subject_key and ":" in r.subject_key
            for r in result
            if r.rule_id.startswith("R0") and r.subject_key
        )
