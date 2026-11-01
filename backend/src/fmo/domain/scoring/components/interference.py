"""Interferenzen (Standardgewicht 15 %).

Formel je Access-Point-Funkmodul::

    Basis   = ramp(Rauschpegel dBm, −80 → 0, −95 → 100)      (unbekannt: 100)
    Abzüge  = 25  bei 2,4 GHz mit mehr als 20 MHz Kanalbreite (überlappt Nachbarkanäle)
              5   bei DFS-Kanal im 5-GHz-Band (52–144): Radarerkennung kann einen
                  Kanalwechsel mit kurzer Unterbrechung erzwingen
    Wert    = max(0, Basis − Abzüge)
    Score   = Mittel über alle Access-Point-Funkmodule

Ein niedriger Rauschpegel (−95 dBm und darunter) bedeutet einen ungestörten Kanal; Werte
oberhalb von −80 dBm deuten auf Störquellen (Mikrowelle, Bluetooth, Funkkameras, Nachbar-WLAN)
hin und verringern den Signal-Rausch-Abstand aller Geräte.
"""

from __future__ import annotations

from fmo.domain.models import Finding, HealthCategory, ScoreComponent, Severity, WifiBand
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import clamp, mean, ramp

DFS_CHANNELS = range(52, 145)
WIDE_24_PENALTY = 25.0
DFS_PENALTY = 5.0
NOISY_DBM = -85


def score_interference(ctx: ScoringContext, weight: float) -> ScoreComponent:
    radios = ctx.topology.access_points()
    findings: list[Finding] = []
    scores: list[float] = []
    known_noise = 0
    dfs_reported = False
    for radio in radios:
        label = ctx.label(radio.node_uid)
        if radio.noise_dbm is not None:
            known_noise += 1
            value = ramp(radio.noise_dbm, -80, -95)
            if radio.noise_dbm > NOISY_DBM:
                findings.append(
                    Finding(
                        severity=Severity.WARNING,
                        code="high_noise",
                        message=f"{label}: erhöhter Rauschpegel auf {radio.band.label} "
                        f"({radio.noise_dbm} dBm).",
                        subject_uid=radio.node_uid,
                    )
                )
        else:
            value = 100.0
        if radio.band is WifiBand.GHZ_2_4 and (radio.channel_width_mhz or 20) > 20:  # noqa: PLR2004
            value -= WIDE_24_PENALTY
            findings.append(
                Finding(
                    severity=Severity.WARNING,
                    code="wide_channel_24ghz",
                    message=f"{label}: 2,4 GHz mit {radio.channel_width_mhz} MHz Kanalbreite – "
                    "20 MHz verringert Überlappungen mit Nachbarnetzen.",
                    subject_uid=radio.node_uid,
                    impact_points=WIDE_24_PENALTY,
                )
            )
        if radio.band is WifiBand.GHZ_5 and radio.channel in DFS_CHANNELS:
            value -= DFS_PENALTY
            if not dfs_reported:
                dfs_reported = True
                findings.append(
                    Finding(
                        severity=Severity.INFO,
                        code="dfs_channel",
                        message=f"5 GHz nutzt den DFS-Kanal {radio.channel}: Bei erkanntem Radar "
                        "muss der Kanal kurzzeitig gewechselt werden.",
                        impact_points=DFS_PENALTY,
                    )
                )
        scores.append(clamp(value))
    noise_values = [r.noise_dbm for r in radios if r.noise_dbm is not None]
    return ScoreComponent(
        category=HealthCategory.INTERFERENCE,
        score=mean(scores),
        weight=weight,
        explanation=(
            "Rauschpegel der Funkkanäle, Kanalbreite im 2,4-GHz-Band und Nutzung von "
            "DFS-Kanälen. Nachbarnetze werden mit dem Kanalscan ergänzt."
        ),
        findings=tuple(findings),
        metrics={
            "radios_evaluated": len(scores),
            "worst_noise_dbm": max(noise_values) if noise_values else None,
        },
        coverage=round(known_noise / len(radios), 3) if radios else 0.0,
    )
