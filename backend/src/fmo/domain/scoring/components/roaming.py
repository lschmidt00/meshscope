"""Roaming und Bandsteuerung (Standardgewicht 10 %).

Formel::

    Haftende Geräte  = Anteil der WLAN-Geräte mit Signal unter −72 dBm
                       Wert = ramp(Anteil, 0,4 → 0, 0,05 → 100)
    Bandsteuerung    = Anteil der 5-GHz-fähigen Geräte, die trotz gutem Signal (≥ −65 dBm)
                       im 2,4-GHz-Band hängen
                       Wert = ramp(Anteil, 0,6 → 0, 0,1 → 100)
    Score            = Mittel der verfügbaren Teilwerte

Ein Gerät mit schwachem Signal im Mesh deutet auf „Sticky Clients“ hin: Es wechselt nicht
zum näheren Access Point. 5-GHz-fähige Geräte, die nah am Access Point (gutes Signal) dennoch
2,4 GHz nutzen, verschenken Geschwindigkeit. Weit entfernte Geräte sind im 2,4-GHz-Band
richtig aufgehoben (größere Reichweite) und zählen nicht als Fehlsteuerung.
"""

from __future__ import annotations

from fmo.domain.models import Finding, HealthCategory, ScoreComponent, Severity, WifiBand
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import mean, ramp

STICKY_DBM = -72
GOOD_SIGNAL_DBM = -65


def score_roaming(ctx: ScoringContext, weight: float) -> ScoreComponent:
    clients = ctx.connected_wlan_clients()
    findings: list[Finding] = []

    with_signal = [(n, link) for n, link in clients if link.signal_dbm is not None]
    sticky = [n for n, link in with_signal if (link.signal_dbm or 0) < STICKY_DBM]
    sticky_share = len(sticky) / len(with_signal) if with_signal else None
    sticky_score = ramp(sticky_share, 0.4, 0.05) if sticky_share is not None else None
    if sticky:
        findings.append(
            Finding(
                Severity.INFO,
                "sticky_clients",
                f"{len(sticky)} Gerät(e) mit schwachem Signal bleiben an ihrem "
                "Access Point (mögliche „Sticky Clients“).",
            )
        )

    capable = [(n, link) for n, link in clients if n.supports_5ghz]
    on_24 = [
        n
        for n, link in capable
        if link.band is WifiBand.GHZ_2_4
        and link.signal_dbm is not None
        and link.signal_dbm >= GOOD_SIGNAL_DBM
    ]
    steering_share = len(on_24) / len(capable) if capable else None
    steering_score = ramp(steering_share, 0.6, 0.1) if steering_share is not None else None
    if steering_share is not None and steering_share > 0.3:  # noqa: PLR2004
        findings.append(
            Finding(
                Severity.WARNING,
                "band_steering",
                f"{len(on_24)} von {len(capable)} 5-GHz-fähigen Geräten nutzen trotz gutem "
                "Signal 2,4 GHz.",
            )
        )

    parts = [sticky_score, steering_score]
    return ScoreComponent(
        category=HealthCategory.ROAMING,
        score=mean(parts),
        weight=weight,
        explanation="Geräte mit schwachem Signal, die nicht wechseln, und Nutzung des 5-GHz-Bands "
        "durch fähige Geräte.",
        findings=tuple(findings),
        metrics={
            "sticky_clients": len(sticky),
            "sticky_share": round(sticky_share, 3) if sticky_share is not None else None,
            "capable_5ghz": len(capable),
            "capable_on_24ghz_good_signal": len(on_24),
        },
        coverage=round(sum(p is not None for p in parts) / len(parts), 3),
    )
