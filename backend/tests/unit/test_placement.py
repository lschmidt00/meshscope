from __future__ import annotations

import pytest

from fmo.domain.models import (
    Medium,
    NodeKind,
    PlacementAdvice,
    PlacementHint,
    PlacementVerdict,
    TopologyLink,
    WifiBand,
)
from fmo.domain.placement.advisor import advise, distance_factor
from tests.topology_factory import MASTER, link, master, node, repeater, topology


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [(-79, -67, 0.4), (-67, -67, 1.0), (-83, -67, 0.29), (-53, -62, 2.0)],
)
def test_distance_factor(current: int, target: int, expected: float) -> None:
    assert distance_factor(current, target) == expected


def _advice(*uplinks: TopologyLink) -> PlacementAdvice:
    rep, links = repeater("r", *uplinks)
    result = advise(topology([master(), rep], links))
    assert len(result) == 1
    return result[0]


def test_move_closer_for_too_far_band() -> None:
    advice = _advice(
        link("a", MASTER, "r", placement=PlacementHint.TOO_FAR, signal=-79),
        link("b", MASTER, "r", band=WifiBand.GHZ_2_4, placement=PlacementHint.OK, signal=-60),
    )
    assert advice.verdict is PlacementVerdict.MOVE_CLOSER
    assert advice.distance_factor == 0.4
    assert advice.parent_label == MASTER
    assert {b.band: b.verdict for b in advice.bands} == {
        WifiBand.GHZ_2_4: PlacementVerdict.KEEP,
        WifiBand.GHZ_5: PlacementVerdict.MOVE_CLOSER,
    }
    assert "40 %" in advice.explanation
    assert "LAN-Kabel oder Powerline" in advice.explanation


def test_use_wired_when_all_bands_hopeless() -> None:
    advice = _advice(
        link("a", MASTER, "r", placement=PlacementHint.TOO_FAR, signal=-84),
        link("b", MASTER, "r", band=WifiBand.GHZ_2_4, signal=-78),
    )
    assert advice.verdict is PlacementVerdict.USE_WIRED
    assert advice.distance_factor is None


def test_move_away_when_all_bands_too_strong() -> None:
    advice = _advice(
        link("a", MASTER, "r", signal=-45),
        link(
            "b", MASTER, "r", band=WifiBand.GHZ_2_4, placement=PlacementHint.TOO_CLOSE, signal=-40
        ),
    )
    assert advice.verdict is PlacementVerdict.MOVE_AWAY
    assert advice.distance_factor == distance_factor(-40, -62)


def test_keep_when_fast_band_ok_and_slow_band_too_close() -> None:
    advice = _advice(
        link("a", MASTER, "r", placement=PlacementHint.OK, signal=-64),
        link(
            "b", MASTER, "r", band=WifiBand.GHZ_2_4, placement=PlacementHint.TOO_CLOSE, signal=-53
        ),
    )
    assert advice.verdict is PlacementVerdict.KEEP
    assert "2,4 GHz" in advice.explanation


def test_signal_fallback_without_avm_hint() -> None:
    assert _advice(link("a", MASTER, "r", signal=-72)).verdict is PlacementVerdict.MOVE_CLOSER
    assert _advice(link("a", MASTER, "r", signal=-62)).verdict is PlacementVerdict.KEEP
    assert _advice(link("a", MASTER, "r", signal=None)).verdict is PlacementVerdict.KEEP


def test_wired_repeater() -> None:
    advice = _advice(link("a", MASTER, "r", medium=Medium.LAN, signal=None))
    assert advice.verdict is PlacementVerdict.WIRED
    assert advice.bands == ()


def test_skips_master_unreachable_and_repeaters_without_uplinks() -> None:
    lost = node("x", NodeKind.MESH_REPEATER, parent=None, hops=None)
    lonely = node("y", NodeKind.MESH_REPEATER)
    assert advise(topology([master(), lost, lonely])) == []
