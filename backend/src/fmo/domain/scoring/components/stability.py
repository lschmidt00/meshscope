"""Mesh-Stabilität (Standardgewicht 20 %).

Formel je Repeater (Start 100 Punkte)::

    nicht mit dem Master verbunden                          → 0
    keine stabile Anbindung (alle WLAN-Uplinks „zu weit“
      oder schwächer als −80 dBm, kein LAN/Powerline)       − 40
    nur ein stabiler WLAN-Uplink (keine Reserve)            − 10
    je Band mit AVM-Bewertung „zu weit entfernt“            − 15
    AVM-Bewertung „zu nah“ (Fläche wird verschenkt)         −  5
    Kette: je Repeater zwischen Gerät und Master            − 10   (max. − 30)
    Verfügbarkeit des primären Uplinks unter 95 %           − (95 − Verfügbarkeit), max. − 25

    Score = Mittel über alle Repeater − 10 je Strukturwechsel im Verlauf (max. − 40)

Ohne Repeater gibt es keine Mesh-Verbindung, die ausfallen kann (Score 100). Strukturwechsel
(z. B. Repeater verliert die 5-GHz-Anbindung) werden aus den Snapshots der letzten 24 Stunden
gezählt; ohne Verlauf sinkt nur die Datenabdeckung.
"""

from __future__ import annotations

from fmo.domain.models import (
    Finding,
    HealthCategory,
    Medium,
    PlacementHint,
    ScoreComponent,
    Severity,
)
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import clamp, mean

UNSTABLE_SIGNAL_DBM = -80
NO_STABLE_UPLINK = 40.0
NO_RESERVE = 10.0
TOO_FAR = 15.0
TOO_CLOSE = 5.0
PER_HOP = 10.0
MAX_HOP_PENALTY = 30.0
AVAILABILITY_TARGET = 95
MAX_AVAILABILITY_PENALTY = 25.0
PER_STRUCTURE_CHANGE = 10.0
MAX_HISTORY_PENALTY = 40.0


def score_stability(ctx: ScoringContext, weight: float) -> ScoreComponent:
    findings: list[Finding] = []
    node_scores: list[float] = []
    topology = ctx.topology

    for node in ctx.repeaters():
        label = ctx.label(node.uid)
        if node.hops is None:
            node_scores.append(0.0)
            findings.append(
                Finding(
                    Severity.CRITICAL,
                    "node_unreachable",
                    f"{label} ist nicht mit dem Mesh Master verbunden.",
                    node.uid,
                    100.0,
                )
            )
            continue
        value = 100.0
        uplinks = topology.uplinks_of(node.uid)
        wired = any(link.medium in {Medium.LAN, Medium.PLC} for link in uplinks)
        wlan = [link for link in uplinks if link.medium is Medium.WLAN]
        stable = [
            link
            for link in wlan
            if link.placement_hint is not PlacementHint.TOO_FAR
            and (link.signal_dbm is None or link.signal_dbm >= UNSTABLE_SIGNAL_DBM)
        ]
        if not wired and wlan:
            if not stable:
                value -= NO_STABLE_UPLINK
                findings.append(
                    Finding(
                        Severity.WARNING,
                        "no_stable_uplink",
                        f"{label} hat keine stabile WLAN-Anbindung.",
                        node.uid,
                        NO_STABLE_UPLINK,
                    )
                )
            elif len(stable) == 1 and len(wlan) >= 1:
                value -= NO_RESERVE
        for link in wlan:
            band = link.band.label if link.band else "WLAN"
            if link.placement_hint is PlacementHint.TOO_FAR:
                value -= TOO_FAR
                findings.append(
                    Finding(
                        Severity.WARNING,
                        "repeater_too_far",
                        f"{label}: laut FRITZ!Box für {band} zu weit vom "
                        "übergeordneten Gerät entfernt.",
                        node.uid,
                        TOO_FAR,
                    )
                )
            elif link.placement_hint is PlacementHint.TOO_CLOSE:
                value -= TOO_CLOSE
                findings.append(
                    Finding(
                        Severity.INFO,
                        "repeater_too_close",
                        f"{label}: laut FRITZ!Box für {band} sehr nah am "
                        "übergeordneten Gerät – ein entfernterer Standort "
                        "würde mehr Fläche abdecken.",
                        node.uid,
                        TOO_CLOSE,
                    )
                )
        if node.hops > 1:
            penalty = min(PER_HOP * (node.hops - 1), MAX_HOP_PENALTY)
            value -= penalty
            findings.append(
                Finding(
                    Severity.INFO,
                    "repeater_chain",
                    f"{label} ist über {node.hops - 1} weitere(n) Repeater "
                    "angebunden (halbiert jeweils die Bandbreite).",
                    node.uid,
                    penalty,
                )
            )
        primary = topology.uplink_of(node.uid)
        if (
            primary is not None
            and primary.availability_pct is not None
            and primary.availability_pct < AVAILABILITY_TARGET
        ):
            penalty = min(AVAILABILITY_TARGET - primary.availability_pct, MAX_AVAILABILITY_PENALTY)
            value -= penalty
            if penalty >= 5:  # noqa: PLR2004
                findings.append(
                    Finding(
                        Severity.WARNING,
                        "low_availability",
                        f"{label}: Anbindung nur zu {primary.availability_pct} % verfügbar.",
                        node.uid,
                        penalty,
                    )
                )
        node_scores.append(clamp(value))

    repeaters = ctx.repeaters()
    base = mean(node_scores) if repeaters else 100.0
    history_penalty = 0.0
    history = ctx.history
    if history is not None and history.structure_changes > 0:
        history_penalty = min(PER_STRUCTURE_CHANGE * history.structure_changes, MAX_HISTORY_PENALTY)
        findings.append(
            Finding(
                Severity.WARNING,
                "topology_changes",
                f"Die Mesh-Struktur hat sich in den letzten "
                f"{history.window_hours} Stunden {history.structure_changes}× "
                "geändert.",
                None,
                history_penalty,
            )
        )
    score = clamp((base or 0.0) - history_penalty) if base is not None else None
    has_history = history is not None and history.snapshot_count > 1
    return ScoreComponent(
        category=HealthCategory.STABILITY,
        score=score,
        weight=weight,
        explanation=(
            "Robustheit der Repeater-Anbindungen: Erreichbarkeit, Reserve über ein zweites Band "
            "oder Kabel, AVM-Standortbewertung, Repeater-Ketten, Verfügbarkeit und "
            "Strukturwechsel im Verlauf."
        ),
        findings=tuple(findings),
        metrics={
            "repeaters": len(repeaters),
            "repeater_score": base,
            "structure_changes": history.structure_changes if history else None,
        },
        coverage=1.0 if has_history or not repeaters else 0.8,
    )
