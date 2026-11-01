"""Auslastung (Standardgewicht 15 %).

Formel::

    Funkmodul-Wert = ramp(verbundene WLAN-Geräte, 30 → 0, 10 → 100)
    Verteilung     = ramp(größter Anteil eines Access Points, 0,9 → 0, 0,5 → 100)
                     (nur bei mindestens 2 Access Points und 6 WLAN-Geräten)
    Score          = 0,6 · Mittel(Funkmodule) + 0,4 · Verteilung   (renormiert)

Bis 10 aktive Geräte je Funkmodul gelten als unkritisch; ab etwa 30 teilen sich zu viele
Geräte die Sendezeit. Hängen fast alle Geräte an einem Access Point, während andere kaum
genutzt werden, bleibt Kapazität ungenutzt (oft ein Hinweis auf ungünstige Standorte).
"""

from __future__ import annotations

from collections import Counter

from fmo.domain.models import Finding, HealthCategory, ScoreComponent, Severity
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import mean, ramp, weighted

CROWDED_RADIO = 20
MIN_CLIENTS_FOR_BALANCE = 6
UNBALANCED_SHARE = 0.75


def score_load(ctx: ScoringContext, weight: float) -> ScoreComponent:
    clients = ctx.connected_wlan_clients()
    per_radio = Counter((link.source_uid, link.band) for _, link in clients)
    per_node = Counter(link.source_uid for _, link in clients)
    findings: list[Finding] = []

    radio_scores: list[float] = []
    for radio in ctx.topology.access_points():
        count = per_radio.get((radio.node_uid, radio.band), 0)
        radio_scores.append(ramp(count, 30, 10))
        if count >= CROWDED_RADIO:
            findings.append(
                Finding(
                    Severity.WARNING,
                    "radio_crowded",
                    f"{ctx.label(radio.node_uid)}: {count} Geräte auf {radio.band.label}.",
                    radio.node_uid,
                )
            )

    ap_nodes = {radio.node_uid for radio in ctx.topology.access_points()}
    balance: float | None = None
    max_share: float | None = None
    total = len(clients)
    if len(ap_nodes) >= 2 and total >= MIN_CLIENTS_FOR_BALANCE:  # noqa: PLR2004
        busiest, busiest_count = per_node.most_common(1)[0]
        max_share = round(busiest_count / total, 3)
        balance = ramp(max_share, 0.9, 0.5)
        if max_share >= UNBALANCED_SHARE:
            findings.append(
                Finding(
                    Severity.INFO,
                    "clients_unbalanced",
                    f"{round(max_share * 100)} % der WLAN-Geräte sind mit "
                    f"{ctx.label(busiest)} verbunden.",
                    busiest,
                )
            )

    radio_mean = mean(radio_scores)
    return ScoreComponent(
        category=HealthCategory.LOAD,
        score=weighted([(radio_mean, 0.6), (balance, 0.4)]),
        weight=weight,
        explanation=(
            "Anzahl der WLAN-Geräte je Funkmodul und ihre Verteilung auf die Access Points."
        ),
        findings=tuple(findings),
        metrics={
            "wlan_clients": total,
            "max_clients_per_radio": max(per_radio.values()) if per_radio else 0,
            "max_share_one_ap": max_share,
        },
        coverage=1.0 if radio_scores else 0.0,
    )
