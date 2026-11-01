from __future__ import annotations

import ipaddress
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from fmo.application.use_cases.topology import topology_from_reading
from fmo.domain.models import (
    HealthCategory,
    MacAddress,
    Medium,
    NodeKind,
    Priority,
    Recommendation,
    RecommendationStatus,
    Severity,
    WifiBand,
)
from fmo.domain.placement.advisor import advise
from fmo.domain.recommendations.engine import RecommendationEngine
from fmo.domain.reporting import (
    Anonymizer,
    ReportInput,
    TrendPoint,
    TrendSection,
    build_report,
    link_summary,
)
from fmo.domain.scoring.scorer import HealthScorer
from tests import topology_factory as tf
from tests.integration.test_health import MASTER_MAC, READING

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
TOPOLOGY = topology_from_reading(READING, root_mac=MASTER_MAC)
SCORER = HealthScorer()
SCORE = SCORER.score(TOPOLOGY)
RECOMMENDATIONS = RecommendationEngine(scorer=SCORER).recommend(TOPOLOGY, SCORE)


def _input(**overrides: object) -> ReportInput:
    values: dict[str, object] = {
        "network_name": "Familie Beispiel",
        "topology": TOPOLOGY,
        "score": SCORE,
        "computed_at": NOW,
        "generated_at": NOW,
        "period_start": NOW - timedelta(days=30),
        "period_end": NOW,
        "app_version": "9.9.9",
        "recommendations": [(r, RecommendationStatus.OPEN) for r in RECOMMENDATIONS],
        "placement": advise(TOPOLOGY),
    }
    values.update(overrides)
    return ReportInput(**values)  # type: ignore[arg-type]


def test_report_contains_all_sections_of_reference_network() -> None:
    report = build_report(_input())

    assert report.meta.network_name == "Familie Beispiel"
    assert report.meta.period_days == 30
    assert report.meta.algorithm_version == SCORE.algorithm_version
    assert report.health.total == SCORE.total == 85.0
    assert report.health.rating == "gut"
    assert [c.label for c in report.health.components] == [
        "Signalqualität",
        "Mesh-Stabilität",
        "Kanalbelegung",
        "Interferenzen",
        "Auslastung",
        "Roaming",
    ]
    # Master zuerst, danach alle Repeater; Clients nicht in der Geräteliste
    assert len(report.devices) == 4
    master = report.devices[0]
    assert master.role == "Mesh Master"
    assert master.connection == ()
    assert master.mac == str(MASTER_MAC)
    assert master.ip_address.startswith("192.168.178.")
    assert sum(d.client_count for d in report.devices) == report.clients.online
    repeater_2400 = next(d for d in report.devices if d.model == "FRITZ!Repeater 2400")
    assert repeater_2400.parent_label == "FRITZ!Box 6690 Cable"
    assert repeater_2400.connection[0].startswith("5 GHz · ")  # Hauptverbindung zuerst
    assert len(repeater_2400.connection) == 2
    assert report.clients.total >= report.clients.online > 0
    assert sum(count for _, count in report.clients.by_connection) == report.clients.online
    assert len(report.recommendations) == len(RECOMMENDATIONS)
    assert [p.device_label for p in report.placement] == [a.node_label for a in advise(TOPOLOGY)]
    assert all(f.severity is not Severity.INFO for f in report.findings)
    assert report.closed_counts == ()


def test_recommendations_sorted_and_closed_ones_counted() -> None:
    def rec(rule: str, priority: Priority, gain: float | None) -> Recommendation:
        return Recommendation(
            rule_id=rule,
            priority=priority,
            category=HealthCategory.SIGNAL,
            title=rule,
            description="d",
            actions=("a",),
            expected_gain_points=gain,
        )

    items = [
        (rec("low", Priority.LOW, 9.0), RecommendationStatus.OPEN),
        (rec("high-small", Priority.HIGH, 1.0), RecommendationStatus.OPEN),
        (rec("high-big", Priority.HIGH, 4.0), RecommendationStatus.OPEN),
        (rec("done", Priority.CRITICAL, None), RecommendationStatus.DONE),
        (rec("dismissed", Priority.LOW, None), RecommendationStatus.DISMISSED),
        (rec("done2", Priority.LOW, None), RecommendationStatus.DONE),
    ]
    report = build_report(_input(recommendations=items))
    assert [r.title for r in report.recommendations] == ["high-big", "high-small", "low"]
    assert report.recommendations[0].priority_label == "Hoch"
    assert report.closed_counts == (("erledigt", 2), ("verworfen", 1))


def test_anonymization_removes_identifying_data_everywhere() -> None:
    report = build_report(_input(), anonymize=True)

    assert report.meta.anonymized
    assert report.meta.network_name == "Mesh-Netzwerk"
    assert all(d.mac == "–" for d in report.devices)
    assert all(d.ip_address in {"–", "192.168.178.x"} for d in report.devices)

    texts = [
        report.meta.network_name,
        *(d.label for d in report.devices),
        *(d.parent_label for d in report.devices),
        *(f.message for f in report.findings),
        *(c.explanation for c in report.health.components),
        *(p.explanation for p in report.placement),
    ]
    for r in report.recommendations:
        texts.extend([r.title, r.description, *r.actions])
    blob = "\n".join(texts)
    for node in TOPOLOGY.nodes:
        if node.mac is not None:
            assert str(node.mac) not in blob
            assert str(node.mac).lower() not in blob
        if node.ip_address is not None:
            assert str(node.ip_address) not in blob
        if node.kind is NodeKind.CLIENT and node.name:
            assert node.name not in blob, node.name
    assert "Familie Beispiel" not in blob
    # Client-Namen in Empfehlungstexten werden durch Platzhalter ersetzt
    assert "Gerät " in blob


def test_anonymizer_aliases_names_and_numbers_duplicate_models() -> None:
    rep_a, links_a = tf.repeater("a", tf.link("la", tf.MASTER, "a"))
    rep_b, links_b = tf.repeater("b", tf.link("lb", tf.MASTER, "b"))
    rep_a = replace(
        rep_a,
        name="Wohnzimmer",
        model="FRITZ!Repeater 1200",
        mac=MacAddress.parse("AA:BB:CC:00:00:01"),
        ip_address=ipaddress.IPv4Address("192.168.178.20"),
    )
    rep_b = replace(
        rep_b,
        name="Büro Max",
        model="FRITZ!Repeater 1200",
        ip_address=ipaddress.IPv6Address("fd00::1"),
    )
    client = replace(tf.node("c"), name="Laptop von Max", model=None)
    topology = tf.topology([tf.master(), rep_a, rep_b, client], [*links_a, *links_b])
    anon = Anonymizer(topology, enabled=True)

    # Nummerierung in Baumreihenfolge (alphabetisch nach Name): „Büro Max“ vor „Wohnzimmer“
    assert anon.label(rep_b) == "FRITZ!Repeater 1200 (1)"
    assert anon.label(rep_a) == "FRITZ!Repeater 1200 (2)"
    assert anon.name(rep_a) == anon.label(rep_a)
    assert anon.label(client) == "Gerät 1"
    assert anon.label(None) == "–"
    assert anon.ip(rep_a.ip_address) == "192.168.178.x"
    assert anon.ip(rep_b.ip_address) == "–"
    assert anon.ip(None) == "–"
    assert anon.mac(rep_a) == "–"
    text = (
        "Wohnzimmer (aa:bb:cc:00:00:01, 192.168.178.20) versorgt Laptop von Max; "
        "192.168.178.200 und Wohnzimmerlampe bleiben."
    )
    assert anon.text(text) == (
        "FRITZ!Repeater 1200 (2) ([MAC], 192.168.178.x) versorgt Gerät 1; "
        "192.168.178.200 und Wohnzimmerlampe bleiben."
    )

    plain = Anonymizer(topology, enabled=False)
    assert plain.label(rep_a) == "FRITZ!Repeater 1200"
    assert plain.name(rep_a) == "Wohnzimmer"
    assert plain.ip(rep_a.ip_address) == "192.168.178.20"
    assert plain.mac(rep_a) == "AA:BB:CC:00:00:01"
    assert plain.text(text) == text


def test_link_summary_formats() -> None:
    wlan = tf.link("l", "m", "x", band=WifiBand.GHZ_2_4, signal=-71, cur=144.4)
    assert link_summary(wlan) == "2,4 GHz · 144 Mbit/s · −71 dBm"
    lan = tf.link("l", "m", "x", medium=Medium.LAN, signal=None, cur=None)
    assert link_summary(replace(lan, cur_rate_tx_mbps=1000.0)) == "LAN · 1000 Mbit/s"
    assert link_summary(replace(lan, cur_rate_tx_mbps=None)) == "LAN"


def test_trend_statistics() -> None:
    empty = TrendSection(points=(), snapshot_count=0, structure_changes=0)
    assert not empty.has_data
    assert empty.minimum is None
    assert empty.mean is None
    assert empty.change is None

    points = tuple(TrendPoint(NOW + timedelta(hours=i), v) for i, v in enumerate([80, 90, 85]))
    trend = TrendSection(points=points, snapshot_count=3, structure_changes=1)
    assert trend.has_data
    assert trend.minimum == 80
    assert trend.maximum == 90
    assert trend.mean == pytest.approx(85)
    assert trend.change == 5


def test_trend_points_are_sorted_and_client_connections_counted() -> None:
    late = TrendPoint(NOW, 80.0)
    early = TrendPoint(NOW - timedelta(days=1), 70.0)
    rep, links = tf.repeater("r", tf.link("lr", tf.MASTER, "r"))
    clients = [
        tf.node("c1", uplink="l1"),
        tf.node("c2", uplink="l2"),
        tf.node("c3", uplink=None),
        tf.node("c4", hops=None, parent=None),
    ]
    client_links = [
        tf.link("l1", tf.MASTER, "c1", band=WifiBand.GHZ_5),
        tf.link("l2", tf.MASTER, "c2", medium=Medium.LAN),
    ]
    topology = tf.topology([tf.master(), rep, *clients], [*links, *client_links])
    score = SCORER.score(topology)
    report = build_report(_input(topology=topology, score=score, trend=[late, early], placement=[]))
    assert [p.value for p in report.trend.points] == [70.0, 80.0]
    assert report.clients.total == 4
    assert report.clients.online == 3
    assert dict(report.clients.by_connection) == {"5 GHz": 1, "LAN": 1, "unbekannt": 1}
    assert report.devices[0].client_count == 3
