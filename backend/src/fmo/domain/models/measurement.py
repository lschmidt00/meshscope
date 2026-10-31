"""Aufzählungen für Messwerte (Zeitreihen im Langformat, siehe ADR-004)."""

from __future__ import annotations

from enum import StrEnum


class MeasurementSubject(StrEnum):
    """Worauf sich ein Messwert bezieht. Bestimmt die Bedeutung von ``subject_key``."""

    NETWORK = "network"  # subject_key: Netzwerk-ID
    DEVICE = "device"  # subject_key: MAC des Geräts
    RADIO = "radio"  # subject_key: "<MAC>/<band>", z. B. "AA:..:FF/5GHz"
    LINK = "link"  # subject_key: "<MAC uplink>><MAC downlink>"
    CLIENT = "client"  # subject_key: MAC des Clients


class MeasurementResolution(StrEnum):
    """Zeitliche Auflösung; Rohwerte werden nach Ablauf der Haltedauer verdichtet."""

    RAW = "raw"
    HOURLY = "hourly"
