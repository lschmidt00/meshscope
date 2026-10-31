"""Klassifikation von Topologie-Knoten (Mesh Master, Mesh Repeater, Router, Repeater, Powerline).

Entscheidungsreihenfolge (erste zutreffende Regel gewinnt):

1. Mesh-Rolle ``master``                      → ``mesh_master``
2. Kein AVM-Gerät                             → ``client``
3. Gerätetyp Powerline                        → ``powerline`` (unabhängig von der Mesh-Rolle;
                                                 ``is_meshed`` bleibt am Knoten erhalten)
4. Im Mesh (``is_meshed``) mit Rolle Repeater → ``mesh_repeater`` (auch FRITZ!Box als Repeater)
5. Gerätetyp Router                           → ``avm_router``
6. Gerätetyp Repeater                         → ``repeater``
7. sonst (AVM, aber unbekannter Typ)          → ``client``
"""

from __future__ import annotations

from fmo.domain.discovery.classification import classify_device_type, is_avm_device
from fmo.domain.models import DeviceType, MeshRole
from fmo.domain.models.topology import NodeKind, ObservedNode


def classify_node(node: ObservedNode) -> tuple[NodeKind, DeviceType]:  # noqa: PLR0911 - Entscheidungstabelle
    device_type = classify_device_type(node.model, node.name)
    if node.mesh_role is MeshRole.MASTER:
        return NodeKind.MESH_MASTER, (
            device_type if device_type is not DeviceType.UNKNOWN else DeviceType.ROUTER
        )
    if not is_avm_device(node.manufacturer, node.model):
        return NodeKind.CLIENT, DeviceType.UNKNOWN
    if device_type is DeviceType.POWERLINE:
        return NodeKind.POWERLINE, device_type
    if node.is_meshed and node.mesh_role is MeshRole.REPEATER:
        return NodeKind.MESH_REPEATER, device_type
    if device_type is DeviceType.ROUTER:
        return NodeKind.AVM_ROUTER, device_type
    if device_type is DeviceType.REPEATER:
        return NodeKind.REPEATER, device_type
    return NodeKind.CLIENT, device_type
