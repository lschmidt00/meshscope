"""Signalqualität (Standardgewicht 25 %).

Formel::

    Backhaul-Verbindung (WLAN) = Mittel( ramp(Signal, −85 → 0, −60 → 100),
                                         ramp(Ratenquote, 0,2 → 0, 0,8 → 100) )
    Backhaul-Verbindung (LAN)  = 100
    Backhaul-Verbindung (Powerline) = ramp(aktuelle Rate, 50 → 0, 400 → 100 Mbit/s)
    Repeater-Wert  = bester seiner Uplinks (bei Mehrband-Backhaul trägt das bessere Band)
    Client-Wert    = ramp(Signal, −80 → 0, −55 → 100)
    Score          = 0,6 · Mittel(Repeater) + 0,4 · Mittel(Clients)   (renormiert, falls eine
                                                                        Gruppe fehlt)

Schwellen nach gängiger WLAN-Praxis: ≥ −60 dBm sehr gut, −67 dBm gut (Video/Telefonie),
−70 dBm ausreichend, ≤ −80 dBm schlecht. Die Ratenquote (aktuelle/maximale PHY-Rate) zeigt,
wie viel der möglichen Geschwindigkeit die Verbindung tatsächlich erreicht.
"""

from __future__ import annotations

from fmo.domain.models import (
    Finding,
    HealthCategory,
    Medium,
    ScoreComponent,
    Severity,
    TopologyLink,
)
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import mean, ramp, weighted

WEAK_BACKHAUL_DBM = -75
WEAK_CLIENT_DBM = -75


def backhaul_link_score(link: TopologyLink) -> float | None:
    if link.medium is Medium.LAN:
        return 100.0
    if link.medium is Medium.PLC:
        rates = [r for r in (link.cur_rate_rx_mbps, link.cur_rate_tx_mbps) if r is not None]
        return ramp(max(rates), 50, 400) if rates else None
    signal = ramp(link.signal_dbm, -85, -60) if link.signal_dbm is not None else None
    ratio = ramp(link.rate_ratio, 0.2, 0.8) if link.rate_ratio is not None else None
    return mean([signal, ratio])


def score_signal(ctx: ScoringContext, weight: float) -> ScoreComponent:
    findings: list[Finding] = []
    repeater_scores: list[float] = []
    for node in ctx.repeaters():
        uplinks = ctx.topology.uplinks_of(node.uid)
        scores = [s for s in (backhaul_link_score(link) for link in uplinks) if s is not None]
        if scores:
            repeater_scores.append(max(scores))
        for link in uplinks:
            if link.signal_dbm is not None and link.signal_dbm < WEAK_BACKHAUL_DBM:
                band = link.band.label if link.band else link.medium.value
                severity = Severity.WARNING if max(scores, default=0) < 60 else Severity.INFO  # noqa: PLR2004
                findings.append(
                    Finding(
                        severity=severity,
                        code="backhaul_weak_signal",
                        message=f"{ctx.label(node.uid)}: Anbindung über {band} schwach "
                        f"({link.signal_dbm} dBm).",
                        subject_uid=node.uid,
                    )
                )

    clients = ctx.connected_wlan_clients()
    client_scores = [
        ramp(link.signal_dbm, -80, -55) for _, link in clients if link.signal_dbm is not None
    ]
    weak = [
        node
        for node, link in clients
        if link.signal_dbm is not None and link.signal_dbm < WEAK_CLIENT_DBM
    ]
    if weak:
        findings.append(
            Finding(
                severity=Severity.INFO,
                code="clients_weak_signal",
                message=f"{len(weak)} WLAN-Gerät(e) mit schwachem Signal "
                f"(unter {WEAK_CLIENT_DBM} dBm).",
            )
        )

    backhaul = mean(repeater_scores)
    client = mean(client_scores)
    score = weighted([(backhaul, 0.6), (client, 0.4)])
    evaluated = len(repeater_scores) + len(client_scores)
    expected = len(ctx.repeaters()) + len(clients)
    return ScoreComponent(
        category=HealthCategory.SIGNAL,
        score=score,
        weight=weight,
        explanation=(
            "Signalstärke und erreichte Datenrate der Repeater-Anbindungen (60 %) sowie "
            "Signalstärke der WLAN-Geräte (40 %)."
        ),
        findings=tuple(findings),
        metrics={
            "backhaul_score": backhaul,
            "client_score": client,
            "clients_evaluated": len(client_scores),
            "weak_clients": len(weak),
        },
        coverage=round(evaluated / expected, 3) if expected else 0.0,
    )
