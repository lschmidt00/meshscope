"""Regeln zu Funkkanälen und Störungen (R06–R09)."""

from __future__ import annotations

from dataclasses import replace
from typing import ClassVar

from fmo.domain.models import (
    HealthCategory,
    Priority,
    Recommendation,
    Topology,
    TopologyRadio,
    WifiBand,
)
from fmo.domain.recommendations.context import (
    RecommendationContext,
    map_radios,
    priority_for_gain,
)
from fmo.domain.scoring.components.channel import BUSY_CHANNEL_PCT
from fmo.domain.scoring.components.interference import DFS_CHANNELS, NOISY_DBM

_CHANNEL_SETTINGS = "In der FRITZ!Box unter „WLAN > Funkkanal“ die Funkkanal-Einstellungen anpassen"


def _same(radio: TopologyRadio, other: TopologyRadio) -> bool:
    return radio.interface_uid == other.interface_uid


class ChannelBusy:
    """R06: Funkkanal stark ausgelastet."""

    rule_id: ClassVar[str] = "R06_channel_busy"
    category: ClassVar[HealthCategory] = HealthCategory.CHANNEL

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        busy = [
            r
            for r in ctx.topology.access_points()
            if r.channel_utilization is not None and r.channel_utilization >= BUSY_CHANNEL_PCT
        ]
        result: list[Recommendation] = []
        for band in WifiBand:
            radios = [r for r in busy if r.band is band]
            if not radios:
                continue

            def transform(topology: Topology, band: WifiBand = band) -> Topology:
                return map_radios(
                    topology,
                    lambda item: (
                        replace(item, channel_utilization=20)
                        if item.band is band and item.is_access_point
                        else item
                    ),
                )

            gain = ctx.simulate_gain(transform)
            worst = max(radios, key=lambda r: r.channel_utilization or 0)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=priority_for_gain(gain, Priority.MEDIUM),
                    category=self.category,
                    title=f"Weniger belegten Funkkanal im {band.label}-Band wählen",
                    description=f"Der Kanal {worst.channel} ist zu {worst.channel_utilization} % "
                    "ausgelastet – meist durch benachbarte WLANs. Alle Geräte in diesem Band "
                    "müssen dadurch öfter warten.",
                    actions=(
                        f"{_CHANNEL_SETTINGS} und die automatische Kanalwahl (Autokanal) "
                        "aktivieren bzw. einen anderen Kanal wählen.",
                        "Im 2,4-GHz-Band nur die überlappungsfreien Kanäle 1, 6 oder 11 (bzw. 13) "
                        "verwenden."
                        if band is WifiBand.GHZ_2_4
                        else "Im 5-GHz-Band stehen deutlich mehr Kanäle zur Verfügung; "
                        "5-GHz-fähige Geräte bevorzugt dort verbinden.",
                    ),
                    expected_gain_points=gain,
                    evidence={
                        "band": band.value,
                        "channel": worst.channel,
                        "utilization_pct": worst.channel_utilization,
                    },
                )
            )
        return result


class WideChannel24:
    """R07: 2,4-GHz-Band mit mehr als 20 MHz Kanalbreite."""

    rule_id: ClassVar[str] = "R07_wide_channel_24ghz"
    category: ClassVar[HealthCategory] = HealthCategory.INTERFERENCE

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        wide = [
            r
            for r in ctx.topology.access_points()
            if r.band is WifiBand.GHZ_2_4 and (r.channel_width_mhz or 20) > 20  # noqa: PLR2004
        ]
        if not wide:
            return []

        def transform(topology: Topology) -> Topology:
            return map_radios(
                topology,
                lambda r: replace(r, channel_width_mhz=20) if r.band is WifiBand.GHZ_2_4 else r,
            )

        gain = ctx.simulate_gain(transform)
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=priority_for_gain(gain, Priority.MEDIUM),
                category=self.category,
                title="2,4-GHz-Band auf 20 MHz Kanalbreite begrenzen",
                description=f"{len(wide)} Funkmodul(e) nutzen im 2,4-GHz-Band "
                f"{wide[0].channel_width_mhz} MHz. Breite Kanäle belegen dort einen Großteil des "
                "Bandes und stören sich mit Nachbarnetzen; 20 MHz ist meist schneller und "
                "stabiler.",
                actions=(
                    f"{_CHANNEL_SETTINGS} und für 2,4 GHz eine Kanalbreite von 20 MHz einstellen "
                    "(Bezeichnung je nach FRITZ!OS-Version).",
                ),
                expected_gain_points=gain,
                evidence={"radios": len(wide), "width_mhz": wide[0].channel_width_mhz},
            )
        ]


class HighNoise:
    """R08: erhöhter Rauschpegel (Störquellen)."""

    rule_id: ClassVar[str] = "R08_high_noise"
    category: ClassVar[HealthCategory] = HealthCategory.INTERFERENCE

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        result: list[Recommendation] = []
        for radio in ctx.topology.access_points():
            if radio.noise_dbm is None or radio.noise_dbm <= NOISY_DBM:
                continue

            def transform(topology: Topology, target: TopologyRadio = radio) -> Topology:
                return map_radios(
                    topology, lambda r: replace(r, noise_dbm=-95) if _same(r, target) else r
                )

            gain = ctx.simulate_gain(transform)
            label = ctx.label(radio.node_uid)
            result.append(
                Recommendation(
                    rule_id=self.rule_id,
                    priority=priority_for_gain(gain, Priority.MEDIUM),
                    category=self.category,
                    title=f"Störquellen in der Nähe von {label} beseitigen",
                    description=f"Der Rauschpegel auf {radio.band.label} liegt bei "
                    f"{radio.noise_dbm} dBm (gut: −95 dBm und darunter). Störquellen verringern "
                    "die Reichweite und Geschwindigkeit aller Geräte.",
                    actions=(
                        f"{label} nicht direkt neben Mikrowelle, Babyphone, Funkkameras, "
                        "Bluetooth-Lautsprechern, USB-3-Geräten oder Netzteilen betreiben.",
                        "Abstand zu Metallflächen und großen Elektrogeräten vergrößern.",
                        "Falls die Störung bleibt: anderen Funkkanal wählen.",
                    ),
                    subject_key=ctx.subject_key(radio.node_uid),
                    subject_label=label,
                    expected_gain_points=gain,
                    evidence={"band": radio.band.value, "noise_dbm": radio.noise_dbm},
                )
            )
        return result


class DfsChannelNotice:
    """R09: 5 GHz auf DFS-Kanal (Hinweis)."""

    rule_id: ClassVar[str] = "R09_dfs_channel"
    category: ClassVar[HealthCategory] = HealthCategory.INTERFERENCE

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]:
        dfs = [
            r
            for r in ctx.topology.access_points()
            if r.band is WifiBand.GHZ_5 and r.channel in DFS_CHANNELS
        ]
        if not dfs:
            return []
        return [
            Recommendation(
                rule_id=self.rule_id,
                priority=Priority.INFO,
                category=self.category,
                title=f"Hinweis: 5 GHz nutzt den DFS-Kanal {dfs[0].channel}",
                description="DFS-Kanäle sind zulässig und oft weniger belegt. Erkennt die "
                "FRITZ!Box ein Radarsignal (z. B. Wetterradar), muss sie den Kanal wechseln; "
                "5-GHz-Geräte verlieren dabei kurz die Verbindung.",
                actions=(
                    "Nur bei regelmäßigen kurzen 5-GHz-Aussetzern: unter „WLAN > Funkkanal“ "
                    "einen Kanal zwischen 36 und 48 festlegen.",
                ),
                evidence={"channel": dfs[0].channel},
            )
        ]
