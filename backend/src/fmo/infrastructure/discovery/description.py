"""Abruf und Auswertung der öffentlichen TR-064-Gerätebeschreibung ``tr64desc.xml``.

Die Datei ist ohne Anmeldung abrufbar und liefert Modell, Hersteller, UDN und die
FRITZ!OS-Version. Sie stammt von einem Gerät im Netz und gilt daher als nicht
vertrauenswürdig: Größe und Zeit sind begrenzt, XML wird mit ``defusedxml`` geparst.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Final
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree as SafeElementTree
from defusedxml.common import DefusedXmlException

from fmo.application.ports.discovery import IPAddress
from fmo.domain.models import DeviceDescription
from fmo.domain.models.discovery import TR064_PORT

logger = logging.getLogger(__name__)

DESCRIPTION_PATH: Final = "/tr64desc.xml"
MAX_DESCRIPTION_BYTES: Final = 512 * 1024


def description_url(address: IPAddress, port: int = TR064_PORT) -> str:
    host = f"[{address}]" if isinstance(address, ipaddress.IPv6Address) else str(address)
    return f"http://{host}:{port}{DESCRIPTION_PATH}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element: Element | None, name: str) -> Element | None:
    if element is None:
        return None
    for child in element:
        if _local(child.tag) == name:
            return child
    return None


def _text(element: Element | None, name: str) -> str | None:
    child = _child(element, name)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def parse_tr64_description(xml: bytes) -> DeviceDescription | None:
    """Parst ``tr64desc.xml``; ``None``, wenn das Dokument kein Gerät beschreibt."""
    try:
        root = SafeElementTree.fromstring(xml)
    except (SafeElementTree.ParseError, DefusedXmlException, ValueError) as exc:
        logger.debug("tr64desc.xml nicht lesbar: %r", exc)
        return None
    device = _child(root, "device")
    if device is None:
        return None
    system = _child(root, "systemVersion")
    minor, patch = _text(system, "Minor"), _text(system, "Patch")
    firmware = f"{int(minor)}.{patch}" if minor and patch and minor.isdigit() else None
    return DeviceDescription(
        friendly_name=_text(device, "friendlyName"),
        manufacturer=_text(device, "manufacturer"),
        model_name=_text(device, "modelName"),
        model_number=_text(device, "modelNumber"),
        serial_number=_text(device, "serialNumber"),
        udn=_text(device, "UDN"),
        firmware_version=firmware,
        firmware_display=_text(system, "Display"),
        hardware_code=_text(system, "HW"),
    )


class HttpDescriptionFetcher:
    """Implementiert ``DescriptionPort``."""

    def __init__(self, *, port: int = TR064_PORT) -> None:
        self._port = port

    async def fetch(self, address: IPAddress, timeout_s: float) -> DeviceDescription | None:
        url = description_url(address, self._port)
        try:
            # trust_env=False: ein System-Proxy darf Anfragen ins LAN nicht umleiten.
            async with (
                httpx.AsyncClient(
                    timeout=timeout_s, trust_env=False, follow_redirects=False
                ) as client,
                client.stream("GET", url) as response,
            ):
                if response.status_code != httpx.codes.OK:
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_DESCRIPTION_BYTES:
                        logger.warning("tr64desc.xml von %s überschreitet Größenlimit", address)
                        return None
        except httpx.HTTPError as exc:
            logger.debug("tr64desc.xml von %s nicht abrufbar: %r", address, exc)
            return None
        return parse_tr64_description(bytes(body))
