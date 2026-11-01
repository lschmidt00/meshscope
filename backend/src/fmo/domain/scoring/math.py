"""Hilfsfunktionen der Bewertung."""

from __future__ import annotations

from collections.abc import Iterable


def ramp(value: float, zero_at: float, full_at: float) -> float:
    """Lineare Abbildung auf 0–100, begrenzt.

    ``zero_at`` ergibt 0 Punkte, ``full_at`` 100 Punkte; dazwischen linear. Funktioniert in
    beide Richtungen, z. B. ``ramp(signal, -85, -60)`` (höher ist besser) oder
    ``ramp(auslastung, 70, 20)`` (niedriger ist besser).
    """
    if zero_at == full_at:
        return 100.0 if value >= full_at else 0.0
    fraction = (value - zero_at) / (full_at - zero_at)
    return round(max(0.0, min(1.0, fraction)) * 100, 2)


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return round(max(low, min(high, value)), 2)


def mean(values: Iterable[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 2) if known else None


def weighted(parts: Iterable[tuple[float | None, float]]) -> float | None:
    """Gewichtetes Mittel; Teile ohne Wert werden herausgenommen und renormiert."""
    known = [(v, w) for v, w in parts if v is not None and w > 0]
    total = sum(w for _, w in known)
    if not known or total == 0:
        return None
    return round(sum(v * w for v, w in known) / total, 2)
