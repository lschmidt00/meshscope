/** Wandelt die API-Topologie in Knoten und Kanten für React Flow um (reine Funktion). */
import type { Edge, Node } from "@xyflow/react";

import type { NodeKind, Topology, TopologyLink, TopologyNode } from "../../api/types";
import { bandLabel, formatRate, mediumLabel } from "../../shared/lib/labels";
import { linkStatus, type Status, statusColorVar } from "../../shared/lib/quality";
import { layoutTopology } from "../../shared/lib/topologyLayout";

export interface UplinkSummary {
  uid: string;
  label: string;
  rate: string;
  signal: string | null;
  status: Status;
  primary: boolean;
}

export interface MeshNodeData extends Record<string, unknown> {
  node: TopologyNode;
  clientCount: number;
  uplinks: UplinkSummary[];
}

export interface MeshEdgeData extends Record<string, unknown> {
  link: TopologyLink;
  status: Status;
  primary: boolean;
}

export const kindColorVar: Record<NodeKind, string> = {
  mesh_master: "var(--series-1)",
  mesh_repeater: "var(--series-2)",
  powerline: "var(--series-3)",
  avm_router: "var(--neutral-node)",
  repeater: "var(--neutral-node)",
  client: "var(--neutral-node)",
};

export function linkLabel(link: TopologyLink): string {
  const medium = link.band ? bandLabel[link.band] : mediumLabel[link.medium];
  const parts = [medium];
  if (link.rate_rx_mbps !== null || link.max_rate_rx_mbps !== null) {
    parts.push(`${formatRate(link.rate_rx_mbps)}/${formatRate(link.max_rate_rx_mbps)} Mbit/s`);
  }
  if (link.signal_dbm !== null) parts.push(`${link.signal_dbm} dBm`);
  return parts.join(" · ");
}

export function summarizeUplink(link: TopologyLink, primary: boolean): UplinkSummary {
  return {
    uid: link.uid,
    label: link.band ? bandLabel[link.band] : mediumLabel[link.medium],
    rate: `${formatRate(link.rate_rx_mbps)}/${formatRate(link.max_rate_rx_mbps)} Mbit/s`,
    signal: link.signal_dbm !== null ? `${link.signal_dbm} dBm` : null,
    status: linkStatus(link),
    primary,
  };
}

/** Anschlusspunkte: primäre Verbindung mittig, zusätzliche Bänder versetzt (keine Überdeckung). */
export const HANDLE = { primary: "primary", extra: "extra" } as const;

export function buildFlowElements(
  topology: Topology,
  { showClients }: { showClients: boolean },
): { nodes: Node<MeshNodeData>[]; edges: Edge<MeshEdgeData>[] } {
  const visible = topology.nodes.filter((n) => showClients || n.kind !== "client");
  const visibleIds = new Set(visible.map((n) => n.uid));
  const clientCount = new Map<string, number>();
  for (const node of topology.nodes) {
    if (node.kind === "client" && node.parent_uid && node.hops !== null) {
      clientCount.set(node.parent_uid, (clientCount.get(node.parent_uid) ?? 0) + 1);
    }
  }
  const positions = layoutTopology({ nodes: visible, root_uid: topology.root_uid });
  const primaryUplinks = new Set(topology.nodes.map((n) => n.uplink_uid).filter(Boolean));

  const nodes: Node<MeshNodeData>[] = visible.map((node) => {
    const uplinks =
      node.kind === "client"
        ? []
        : topology.links
            .filter((link) => link.is_uplink && link.target_uid === node.uid)
            .map((link) => summarizeUplink(link, primaryUplinks.has(link.uid)))
            .sort((a, b) => Number(b.primary) - Number(a.primary));
    return {
      id: node.uid,
      type: "mesh",
      position: positions.get(node.uid) ?? { x: 0, y: 0 },
      data: { node, clientCount: showClients ? 0 : (clientCount.get(node.uid) ?? 0), uplinks },
      draggable: true,
    };
  });

  const edges: Edge<MeshEdgeData>[] = topology.links
    .filter((link) => link.is_uplink && visibleIds.has(link.source_uid) && visibleIds.has(link.target_uid))
    .map((link) => {
      const status = linkStatus(link);
      const primary = primaryUplinks.has(link.uid);
      const backhaul = link.is_backhaul;
      // Verbindungsdaten stehen in der Karte des Zielknotens; Kanten bleiben unbeschriftet,
      // damit sich nichts überlagert. Details zeigt ein Klick auf die Kante.
      const handle = primary ? HANDLE.primary : HANDLE.extra;
      return {
        id: link.uid,
        source: link.source_uid,
        target: link.target_uid,
        sourceHandle: handle,
        targetHandle: handle,
        interactionWidth: 16,
        data: { link, status, primary },
        style: {
          stroke: statusColorVar[status],
          strokeWidth: backhaul ? 2 : 1,
          cursor: "pointer",
          ...(primary ? {} : { strokeDasharray: "6 4" }),
        },
      };
    });
  return { nodes, edges };
}
