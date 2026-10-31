from __future__ import annotations

import pytest

from fmo.core.errors import ValidationError
from fmo.domain.models import MacAddress


@pytest.mark.parametrize(
    "raw",
    [
        "3c:a6:2f:01:02:0a",
        "3C-A6-2F-01-02-0A",
        "3ca6.2f01.020a",
        "3CA62F01020A",
        "  3c:a6:2f:01:02:0a  ",
    ],
)
def test_parse_normalizes_supported_formats(raw: str) -> None:
    assert MacAddress.parse(raw).value == "3C:A6:2F:01:02:0A"


@pytest.mark.parametrize(
    "raw",
    ["", "3c:a6:2f:01:02", "3c:a6:2f:01:02:0g", "3c:a6-2f:01:02:0a", "3ca62f01020a00", "foo"],
)
def test_parse_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(ValidationError):
        MacAddress.parse(raw)


def test_validation_error_is_value_error() -> None:
    with pytest.raises(ValueError, match="Ungültige MAC-Adresse"):
        MacAddress.parse("nope")


def test_direct_construction_requires_canonical_form() -> None:
    with pytest.raises(ValidationError):
        MacAddress("3c:a6:2f:01:02:0a")
    with pytest.raises(ValidationError):
        MacAddress("3C-A6-2F-01-02-0A")


def test_properties() -> None:
    mac = MacAddress.parse("3C:A6:2F:01:02:0A")
    assert mac.oui == "3C:A6:2F"
    assert not mac.is_locally_administered
    assert not mac.is_multicast
    assert str(mac) == "3C:A6:2F:01:02:0A"
    assert MacAddress.parse("DA:A1:19:00:00:01").is_locally_administered
    assert MacAddress.parse("01:00:5E:00:00:FB").is_multicast


def test_value_object_equality_and_hash() -> None:
    assert MacAddress.parse("3ca62f01020a") == MacAddress.parse("3C-A6-2F-01-02-0A")
    assert len({MacAddress.parse("3ca62f01020a"), MacAddress.parse("3C:A6:2F:01:02:0A")}) == 1
