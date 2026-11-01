"""Kanalbelegung (Standardgewicht 15 %).

Formel::

    Funkmodul-Wert = ramp(Kanalauslastung %, 70 → 0, 20 → 100)
    Score          = Mittel über alle Access-Point-Funkmodule

Die Kanalauslastung meldet die FRITZ!Box je Funkmodul; sie enthält auch die Belegung durch
Nachbarnetze. Bis 20 % gilt ein Kanal als frei, ab 70 % als überlastet (Wartezeiten, Latenz).
Eine eigene Analyse der Nachbarnetze (Anzahl, Signalstärke) folgt mit dem Kanalscan.
"""

from __future__ import annotations

from fmo.domain.models import Finding, HealthCategory, ScoreComponent, Severity
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import mean, ramp

BUSY_CHANNEL_PCT = 50


def score_channel(ctx: ScoringContext, weight: float) -> ScoreComponent:
    radios = ctx.topology.access_points()
    findings: list[Finding] = []
    scores: list[float] = []
    for radio in radios:
        if radio.channel_utilization is None:
            continue
        scores.append(ramp(radio.channel_utilization, 70, 20))
        if radio.channel_utilization >= BUSY_CHANNEL_PCT:
            findings.append(
                Finding(
                    severity=Severity.WARNING,
                    code="channel_busy",
                    message=f"{ctx.label(radio.node_uid)}: Kanal {radio.channel} "
                    f"({radio.band.label}) zu {radio.channel_utilization} % ausgelastet.",
                    subject_uid=radio.node_uid,
                )
            )
    utilizations = [r.channel_utilization for r in radios if r.channel_utilization is not None]
    return ScoreComponent(
        category=HealthCategory.CHANNEL,
        score=mean(scores),
        weight=weight,
        explanation="Auslastung der genutzten Funkkanäle laut FRITZ!Box (inkl. Nachbarnetze).",
        findings=tuple(findings),
        metrics={
            "radios_evaluated": len(scores),
            "max_utilization_pct": max(utilizations) if utilizations else None,
        },
        coverage=round(len(scores) / len(radios), 3) if radios else 0.0,
    )
