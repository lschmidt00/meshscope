"""Value Object für MAC-Adressen (EUI-48)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from fmo.core.errors import ValidationError

_HEX_ONLY: Final = re.compile(r"^[0-9A-Fa-f]{12}$")
_SEPARATED: Final = re.compile(r"^[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}$")
_CISCO_DOTTED: Final = re.compile(r"^[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}$")


@dataclass(frozen=True, slots=True)
class MacAddress:
    """Normalisierte MAC-Adresse im Format ``AA:BB:CC:DD:EE:FF``.

    Akzeptierte Eingabeformate: ``aa:bb:cc:dd:ee:ff``, ``aa-bb-cc-dd-ee-ff`` (Windows),
    ``aabb.ccdd.eeff`` und ``aabbccddeeff``.
    """

    value: str

    def __post_init__(self) -> None:
        if not _SEPARATED.match(self.value) or self.value != self.value.upper():
            msg = f"MacAddress erwartet kanonische Form, erhalten: {self.value!r}"
            raise ValidationError(msg)
        if ":" not in self.value:
            msg = f"MacAddress erwartet ':' als Trennzeichen, erhalten: {self.value!r}"
            raise ValidationError(msg)

    @classmethod
    def parse(cls, raw: str) -> MacAddress:
        """Parst eine MAC-Adresse aus einem der unterstützten Formate."""
        candidate = raw.strip()
        if _SEPARATED.match(candidate) or _CISCO_DOTTED.match(candidate):
            hex_digits = re.sub(r"[:\-.]", "", candidate)
        elif _HEX_ONLY.match(candidate):
            hex_digits = candidate
        else:
            raise ValidationError(f"Ungültige MAC-Adresse: {raw!r}", details={"value": raw})
        upper = hex_digits.upper()
        return cls(":".join(upper[i : i + 2] for i in range(0, 12, 2)))

    @property
    def oui(self) -> str:
        """Herstellerpräfix (Organizationally Unique Identifier), z. B. ``3C:A6:2F``."""
        return self.value[:8]

    @property
    def is_locally_administered(self) -> bool:
        """True für zufällige/private MACs (z. B. Smartphones mit MAC-Randomisierung)."""
        return bool(int(self.value[:2], 16) & 0b10)

    @property
    def is_multicast(self) -> bool:
        return bool(int(self.value[:2], 16) & 0b01)

    def __str__(self) -> str:
        return self.value
