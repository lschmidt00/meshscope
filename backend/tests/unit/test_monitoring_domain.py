from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from fmo.application.ports.repositories import CatalogEntry
from fmo.application.use_cases.monitoring import build_catalog, node_labels, subject_label
from fmo.domain.models import MeasurementSubject
from fmo.domain.monitoring.metrics import METRICS, extract_measurements
from fmo.domain.monitoring.retention import (
    RawSample,
    RetentionPolicy,
    ScoreRef,
    SnapshotRef,
    aggregate_hourly,
    scores_to_delete,
    snapshots_to_delete,
)
from fmo.domain.scoring.scorer import HealthScorer
from fmo.domain.topology.builder import build_topology
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from tests.fakes import FIXTURES

T0 = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
RAW = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
TOPOLOGY = build_topology(parse_mesh_observation(RAW))


class TestExtraction:
    def test_real_network(self) -> None:
        points = extract_measurements(TOPOLOGY, HealthScorer().score(TOPOLOGY), T0)
        by_type = Counter(p.subject_type for p in points)
        assert by_type == {
            MeasurementSubject.NETWORK: 9,
            MeasurementSubject.LINK: 30,  # 3 Repeater × 2 Bänder × 5 Metriken
            MeasurementSubject.RADIO: 32,  # 8 AP-Funkmodule × 4 Metriken
            MeasurementSubject.CLIENT: 14,
        }
        assert all(p.ts == T0 for p in points)
        assert all(p.unit == METRICS[p.metric].unit for p in points)
        assert all(len(p.subject_key) <= 64 for p in points)
        values = {(p.metric, p.subject_key): p.value for p in points}
        assert values[("network.health_score", "network")] == 85.0
        assert values[("network.score_roaming", "network")] == 49.03
        assert values[("network.wlan_clients", "network")] == 14

    def test_link_keys_and_values(self) -> None:
        points = extract_measurements(TOPOLOGY, None, T0)
        repeater = next(n for n in TOPOLOGY.nodes if n.model == "FRITZ!Repeater 2400")
        key = f"60:B5:8D:00:00:01>{repeater.mac}/5GHz"
        values = {p.metric: p.value for p in points if p.subject_key == key}
        assert values["link.signal_dbm"] == -79
        assert values["link.rate_ratio_pct"] == pytest.approx(19.69, abs=0.01)
        assert values["link.availability_pct"] == 99
        assert not any(p.metric.startswith("network.score") for p in points)

    def test_radio_client_count(self) -> None:
        points = extract_measurements(TOPOLOGY, None, T0)
        clients = sum(p.value for p in points if p.metric == "radio.clients")
        wlan = next(p.value for p in points if p.metric == "network.wlan_clients")
        assert clients == wlan


class TestRetentionRules:
    def test_policy_validation(self) -> None:
        RetentionPolicy()
        with pytest.raises(ValueError, match="Aufbewahrung"):
            RetentionPolicy(raw_days=10, hourly_days=5)
        with pytest.raises(ValueError, match="snapshot_full_days"):
            RetentionPolicy(snapshot_full_days=0)

    def test_aggregate_hourly(self) -> None:
        samples = [
            RawSample(
                MeasurementSubject.LINK,
                "a",
                "link.signal_dbm",
                "dBm",
                value,
                T0 + timedelta(minutes=m),
            )
            for value, m in [(-60, 0), (-70, 15), (-80, 59), (-50, 60)]
        ]
        result = aggregate_hourly(samples)
        assert [(a.hour, a.mean, a.count) for a in result] == [
            (T0, -70.0, 3),
            (T0 + timedelta(hours=1), -50.0, 1),
        ]

    def test_snapshots_keep_first_of_day_and_structure_changes(self) -> None:
        refs = [
            SnapshotRef(1, T0 - timedelta(days=5, hours=2), "a"),  # erster des Tages
            SnapshotRef(2, T0 - timedelta(days=5, hours=1), "a"),  # unverändert → weg
            SnapshotRef(3, T0 - timedelta(days=5), "b"),  # Wechsel → bleibt
            SnapshotRef(4, T0 - timedelta(days=5) + timedelta(minutes=15), "b"),  # weg
            SnapshotRef(5, T0 - timedelta(days=4), "b"),  # neuer Tag → bleibt
            SnapshotRef(6, T0 - timedelta(hours=1), "b"),  # jünger als cutoff → bleibt
        ]
        assert snapshots_to_delete(refs, cutoff=T0 - timedelta(days=2)) == [2, 4]

    def test_scores_thin_to_hourly_and_drop_old(self) -> None:
        refs = [
            ScoreRef(1, T0 - timedelta(days=400)),
            ScoreRef(2, T0 - timedelta(days=10, minutes=50)),
            ScoreRef(3, T0 - timedelta(days=10, minutes=35)),
            ScoreRef(4, T0 - timedelta(days=10, minutes=5)),
            ScoreRef(5, T0 - timedelta(days=9, hours=5)),
            ScoreRef(6, T0 - timedelta(days=1)),
        ]
        doomed = scores_to_delete(
            refs, thin_before=T0 - timedelta(days=7), drop_before=T0 - timedelta(days=365)
        )
        assert doomed == [1, 2, 3]  # 4 ist der letzte seiner Stunde, 5 allein, 6 zu jung


class TestLabels:
    def test_subject_labels(self) -> None:
        labels = node_labels(TOPOLOGY)
        repeater = next(n for n in TOPOLOGY.nodes if n.model == "FRITZ!Repeater 2400")
        assert subject_label("network", labels) == "Netzwerk"
        assert (
            subject_label(f"60:B5:8D:00:00:01>{repeater.mac}/5GHz", labels)
            == "FRITZ!Repeater 2400 · 5 GHz"
        )
        assert subject_label(f"{repeater.mac}/2.4GHz", labels) == "FRITZ!Repeater 2400 · 2,4 GHz"
        assert (
            subject_label("AA:AA:AA:AA:AA:AA>BB:BB:BB:BB:BB:BB/lan", {})
            == "BB:BB:BB:BB:BB:BB · LAN"
        )
        assert subject_label("CC:CC:CC:CC:CC:CC", {}) == "CC:CC:CC:CC:CC:CC"

    def test_catalog_groups_and_orders(self) -> None:
        entries = [
            CatalogEntry("link.signal_dbm", MeasurementSubject.LINK, "x>B/5GHz", "dBm", 3, T0),
            CatalogEntry("link.signal_dbm", MeasurementSubject.LINK, "x>A/5GHz", "dBm", 3, T0),
            CatalogEntry(
                "network.health_score", MeasurementSubject.NETWORK, "network", "Punkte", 2, T0
            ),
            CatalogEntry("unknown.metric", MeasurementSubject.NETWORK, "network", "", 1, T0),
        ]
        catalog = build_catalog(entries, {"A": "Alpha", "B": "Beta"})
        assert [item.metric for item in catalog] == ["network.health_score", "link.signal_dbm"]
        assert catalog[1].subjects == [("x>A/5GHz", "Alpha · 5 GHz"), ("x>B/5GHz", "Beta · 5 GHz")]
        assert catalog[0].label == "Health-Score"
