"""Ableitung von Messwerten aus Topologie und Health-Score.

Jeder Messlauf erzeugt Zeitreihenpunkte im Langformat (siehe ADR-004). ``subject_key`` ist
stabil über Neustarts hinweg, weil er auf MAC-Adressen beruht:

* **Netz** (``network``): ``network.health_score``, ``network.score_<kategorie>``,
  ``network.wlan_clients``, ``network.devices_online``
* **Link** (``<MAC oben>><MAC unten>/<Band oder Medium>``): ``link.signal_dbm``,
  ``link.rate_rx_mbps``, ``link.rate_tx_mbps``, ``link.rate_ratio_pct``, ``link.availability_pct``
* **Funkmodul** (``<MAC>/<Band>``): ``radio.channel_utilization_pct``, ``radio.noise_dbm``,
  ``radio.channel``, ``radio.clients``
* **Gerät** (``<MAC>``): ``client.signal_dbm``
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from fmo.domain.models import (
    HealthScore,
    MeasurementSubject,
    Medium,
    NodeKind,
    Topology,
    TopologyLink,
)

NETWORK_SUBJECT: Final = "network"


@dataclass(frozen=True, slots=True)
class MeasurementPoint:
    subject_type: MeasurementSubject
    subject_key: str
    metric: str
    value: float
    unit: str
    ts: datetime


@dataclass(frozen=True, slots=True)
class MetricInfo:
    metric: str
    subject_type: MeasurementSubject
    label: str
    unit: str


METRICS: Final[dict[str, MetricInfo]] = {
    info.metric: info
    for info in (
        MetricInfo("network.health_score", MeasurementSubject.NETWORK, "Health-Score", "Punkte"),
        MetricInfo("network.score_signal", MeasurementSubject.NETWORK, "Signalqualität", "Punkte"),
        MetricInfo(
            "network.score_stability", MeasurementSubject.NETWORK, "Mesh-Stabilität", "Punkte"
        ),
        MetricInfo("network.score_channel", MeasurementSubject.NETWORK, "Kanalbelegung", "Punkte"),
        MetricInfo(
            "network.score_interference", MeasurementSubject.NETWORK, "Interferenzen", "Punkte"
        ),
        MetricInfo("network.score_load", MeasurementSubject.NETWORK, "Auslastung", "Punkte"),
        MetricInfo("network.score_roaming", MeasurementSubject.NETWORK, "Roaming", "Punkte"),
        MetricInfo("network.wlan_clients", MeasurementSubject.NETWORK, "WLAN-Geräte", "Geräte"),
        MetricInfo("network.devices_online", MeasurementSubject.NETWORK, "Geräte online", "Geräte"),
        MetricInfo(
            "link.signal_dbm", MeasurementSubject.LINK, "Signal der Repeater-Anbindung", "dBm"
        ),
        MetricInfo(
            "link.rate_rx_mbps",
            MeasurementSubject.LINK,
            "Rate der Repeater-Anbindung (Empfang)",
            "Mbit/s",
        ),
        MetricInfo(
            "link.rate_tx_mbps",
            MeasurementSubject.LINK,
            "Rate der Repeater-Anbindung (Senden)",
            "Mbit/s",
        ),
        MetricInfo("link.rate_ratio_pct", MeasurementSubject.LINK, "Anteil der Maximalrate", "%"),
        MetricInfo(
            "link.availability_pct", MeasurementSubject.LINK, "Verfügbarkeit der Anbindung", "%"
        ),
        MetricInfo(
            "radio.channel_utilization_pct", MeasurementSubject.RADIO, "Kanalauslastung", "%"
        ),
        MetricInfo("radio.noise_dbm", MeasurementSubject.RADIO, "Rauschpegel", "dBm"),
        MetricInfo("radio.channel", MeasurementSubject.RADIO, "Funkkanal", ""),
        MetricInfo("radio.clients", MeasurementSubject.RADIO, "Geräte je Funkmodul", "Geräte"),
        MetricInfo("client.signal_dbm", MeasurementSubject.CLIENT, "Signal der Geräte", "dBm"),
    )
}


def link_subject_key(source_mac: str, target_mac: str, link: TopologyLink) -> str:
    suffix = link.band.value if link.band else link.medium.value
    return f"{source_mac}>{target_mac}/{suffix}"


def extract_measurements(
    topology: Topology, score: HealthScore | None, ts: datetime
) -> list[MeasurementPoint]:
    """Alle Messwerte eines Laufs; unbekannte Werte werden ausgelassen."""
    return [point for point in _iter_points(topology, score, ts) if math.isfinite(point.value)]


def _point(
    subject: MeasurementSubject, key: str, metric: str, value: float, ts: datetime
) -> MeasurementPoint:
    return MeasurementPoint(subject, key, metric, float(value), METRICS[metric].unit, ts)


def _iter_points(
    topology: Topology, score: HealthScore | None, ts: datetime
) -> Iterator[MeasurementPoint]:
    network = MeasurementSubject.NETWORK
    if score is not None:
        yield _point(network, NETWORK_SUBJECT, "network.health_score", score.total, ts)
        for component in score.components:
            if component.score is not None:
                metric = f"network.score_{component.category.value}"
                yield _point(network, NETWORK_SUBJECT, metric, component.score, ts)

    online_clients = [n for n in topology.clients if n.hops is not None]
    wlan_links = [
        link
        for node in online_clients
        if (link := topology.uplink_of(node.uid)) is not None and link.medium is Medium.WLAN
    ]
    yield _point(network, NETWORK_SUBJECT, "network.devices_online", len(online_clients), ts)
    yield _point(network, NETWORK_SUBJECT, "network.wlan_clients", len(wlan_links), ts)

    yield from _link_points(topology, ts)
    yield from _radio_points(topology, wlan_links, ts)

    for node in online_clients:
        link = topology.uplink_of(node.uid)
        if node.mac is not None and link is not None and link.signal_dbm is not None:
            yield _point(
                MeasurementSubject.CLIENT, node.mac.value, "client.signal_dbm", link.signal_dbm, ts
            )


def _link_points(topology: Topology, ts: datetime) -> Iterator[MeasurementPoint]:
    for link in topology.links:
        if not (link.is_uplink and link.is_backhaul):
            continue
        source, target = topology.node(link.source_uid), topology.node(link.target_uid)
        if source is None or target is None or source.mac is None or target.mac is None:
            continue
        key = link_subject_key(source.mac.value, target.mac.value, link)
        subject = MeasurementSubject.LINK
        values: list[tuple[str, float | None]] = [
            ("link.signal_dbm", link.signal_dbm),
            ("link.rate_rx_mbps", link.cur_rate_rx_mbps),
            ("link.rate_tx_mbps", link.cur_rate_tx_mbps),
            ("link.rate_ratio_pct", link.rate_ratio * 100 if link.rate_ratio is not None else None),
            ("link.availability_pct", link.availability_pct),
        ]
        for metric, value in values:
            if value is not None:
                yield _point(subject, key, metric, value, ts)


def _radio_points(
    topology: Topology, wlan_links: list[TopologyLink], ts: datetime
) -> Iterator[MeasurementPoint]:
    clients_per_radio = Counter((link.source_uid, link.band) for link in wlan_links)
    for radio in topology.access_points():
        node = topology.node(radio.node_uid)
        if node is None or node.mac is None or node.kind is NodeKind.CLIENT:
            continue
        key = f"{node.mac.value}/{radio.band.value}"
        subject = MeasurementSubject.RADIO
        values: list[tuple[str, float | None]] = [
            ("radio.channel_utilization_pct", radio.channel_utilization),
            ("radio.noise_dbm", radio.noise_dbm),
            ("radio.channel", radio.channel),
            ("radio.clients", clients_per_radio.get((radio.node_uid, radio.band), 0)),
        ]
        for metric, value in values:
            if value is not None:
                yield _point(subject, key, metric, value, ts)
