"""Standortberatung für Repeater.

Je Repeater und Band wird bewertet, ob der Standort für die Funkanbindung an das übergeordnete
Gerät passt. Grundlage (in dieser Reihenfolge):

1. **AVM-Standortbewertung** (``client_position``: ok / zu weit / zu nah) – die FRITZ!Box
   kennt ihre eigenen Messungen am besten.
2. **Signalstärke am Repeater**: Zielkorridor −67 … −55 dBm. Schwächer → näher heran,
   stärker als −50 dBm → Fläche wird verschenkt.

Entscheidung je Repeater:

* Ein Band „zu weit“ und das schnelle 5-GHz-Band betroffen → **näher heran**. Erreicht auch das
  beste Band nicht mehr als −75 dBm, hilft ein neuer Standort allein selten → **Kabel/Powerline**.
* Alle Bänder „zu nah“ bzw. stärker als −50 dBm → **weiter weg**.
* Sonst → **beibehalten** (z. B. 5 GHz ok und 2,4 GHz „zu nah“: das schnelle Band hat Vorrang).

**Entfernungsschätzung** über das Log-Distanz-Modell für Innenräume::

    Δ dB = 10 · n · log10(d_alt / d_neu)    mit n = 3 (Wohnung, einige Wände)
    Faktor = d_neu / d_alt = 10 ^ ((Signal_ist − Signal_ziel) / (10 · n))

Beispiel: −79 dBm → Ziel −67 dBm ergibt Faktor 0,40 (auf rund 40 % der heutigen Entfernung).
Wände, Decken und Möbel verändern das reale Verhalten deutlich; der Faktor ist eine Orientierung.
"""

from __future__ import annotations

from fmo.domain.models import (
    Medium,
    PlacementHint,
    Topology,
    TopologyLink,
    TopologyNode,
    WifiBand,
)
from fmo.domain.models.recommendation import BandAssessment, PlacementAdvice, PlacementVerdict

PATH_LOSS_EXPONENT = 3.0
TARGET_MIN_DBM = -67
"""Schwächstes empfohlenes Signal am Repeater (Unterkante des Zielkorridors)."""
TARGET_SWEET_DBM = -62
"""Mitte des Zielkorridors – Ziel beim Weiter-weg-Stellen."""
TOO_STRONG_DBM = -50
HOPELESS_DBM = -75
"""Unterhalb dieses Wertes auf dem besten Band reicht ein Standortwechsel selten aus."""


def distance_factor(
    current_dbm: float, target_dbm: float, exponent: float = PATH_LOSS_EXPONENT
) -> float:
    """Geschätzter Entfernungsfaktor, um von ``current_dbm`` auf ``target_dbm`` zu kommen."""
    return round(10 ** ((current_dbm - target_dbm) / (10 * exponent)), 2)


def _band_verdict(link: TopologyLink) -> PlacementVerdict:
    if link.placement_hint is PlacementHint.TOO_FAR:
        return PlacementVerdict.MOVE_CLOSER
    if link.placement_hint is PlacementHint.TOO_CLOSE:
        return PlacementVerdict.MOVE_AWAY
    if link.placement_hint is PlacementHint.OK:
        return PlacementVerdict.KEEP
    if link.signal_dbm is not None and link.signal_dbm < TARGET_MIN_DBM:
        return PlacementVerdict.MOVE_CLOSER
    if link.signal_dbm is not None and link.signal_dbm > TOO_STRONG_DBM:
        return PlacementVerdict.MOVE_AWAY
    return PlacementVerdict.KEEP


def _label(node: TopologyNode | None) -> str | None:
    if node is None:
        return None
    return node.model or node.name or node.uid


def advise_node(topology: Topology, node: TopologyNode) -> PlacementAdvice | None:
    uplinks = topology.uplinks_of(node.uid)
    if not uplinks:
        return None
    parent = topology.node(node.parent_uid) if node.parent_uid else None
    label = _label(node) or node.uid
    parent_label = _label(parent) or "übergeordnetes Gerät"

    def make(
        verdict: PlacementVerdict,
        bands: tuple[BandAssessment, ...],
        factor: float | None,
        explanation: str,
    ) -> PlacementAdvice:
        return PlacementAdvice(
            node_uid=node.uid,
            node_label=label,
            parent_uid=node.parent_uid,
            parent_label=_label(parent),
            verdict=verdict,
            bands=bands,
            distance_factor=factor,
            explanation=explanation,
        )

    if any(link.medium in {Medium.LAN, Medium.PLC} for link in uplinks):
        return make(
            PlacementVerdict.WIRED,
            (),
            None,
            "Per Kabel bzw. Powerline angebunden – der Standort kann frei nach der "
            "gewünschten WLAN-Abdeckung gewählt werden.",
        )

    wlan = sorted(
        (link for link in uplinks if link.medium is Medium.WLAN and link.band is not None),
        key=lambda link: list(WifiBand).index(link.band),  # type: ignore[arg-type]
    )
    bands = tuple(
        BandAssessment(
            band=link.band,  # type: ignore[arg-type]
            signal_dbm=link.signal_dbm,
            rate_ratio=link.rate_ratio,
            avm_hint=link.placement_hint,
            verdict=_band_verdict(link),
        )
        for link in wlan
    )
    verdicts = {b.verdict for b in bands}
    signals = [b.signal_dbm for b in bands if b.signal_dbm is not None]
    best_signal = max(signals) if signals else None
    closer = [b for b in bands if b.verdict is PlacementVerdict.MOVE_CLOSER]

    if closer:
        if best_signal is not None and best_signal < HOPELESS_DBM:
            return make(
                PlacementVerdict.USE_WIRED,
                bands,
                None,
                f"{label} empfängt {parent_label} auf allen Bändern nur schwach "
                f"(bestes Signal {best_signal} dBm). Eine Anbindung per LAN-Kabel oder "
                "Powerline ist hier verlässlicher als ein neuer Standort.",
            )
        reference = min((b.signal_dbm for b in closer if b.signal_dbm is not None), default=None)
        factor = distance_factor(reference, TARGET_MIN_DBM) if reference is not None else None
        bands_text = " und ".join(b.band.label for b in closer)
        distance_text = (
            f" Richtwert: auf etwa {round(factor * 100)} % der heutigen Entfernung "
            f"(oder ein bis zwei Wände/Decken weniger)."
            if factor is not None
            else ""
        )
        return make(
            PlacementVerdict.MOVE_CLOSER,
            bands,
            factor,
            f"{label} steht für {bands_text} zu weit von {parent_label} entfernt. "
            f"Näher heran gestellt, kann die schnellere Anbindung genutzt werden.{distance_text} "
            "Dafür reicht das WLAN des Repeaters weniger weit nach außen – ist das nicht "
            "gewünscht, ist eine Anbindung per LAN-Kabel oder Powerline die Alternative.",
        )

    if verdicts == {PlacementVerdict.MOVE_AWAY}:
        factor = distance_factor(best_signal, TARGET_SWEET_DBM) if best_signal is not None else None
        distance_text = (
            f" Richtwert: bis etwa {factor:.1f}-fache Entfernung möglich."
            if factor is not None
            else ""
        )
        return make(
            PlacementVerdict.MOVE_AWAY,
            bands,
            factor,
            f"{label} steht sehr nah an {parent_label}. Weiter entfernt – Richtung "
            f"der Räume mit schwachem WLAN – deckt er mehr Fläche ab.{distance_text}",
        )

    note = ""
    if PlacementVerdict.MOVE_AWAY in verdicts:
        away = ", ".join(b.band.label for b in bands if b.verdict is PlacementVerdict.MOVE_AWAY)
        note = (
            f" Für {away} könnte er weiter entfernt stehen; die übrigen Bänder sind gut "
            "angebunden und haben Vorrang."
        )
    return make(PlacementVerdict.KEEP, bands, None, f"Standort von {label} ist passend.{note}")


def advise(topology: Topology) -> list[PlacementAdvice]:
    """Standortberatung für alle Repeater (Infrastruktur außer dem Master)."""
    result: list[PlacementAdvice] = []
    for node in topology.infrastructure:
        if node.uid == topology.root_uid or node.hops is None:
            continue
        advice = advise_node(topology, node)
        if advice is not None:
            result.append(advice)
    return result
