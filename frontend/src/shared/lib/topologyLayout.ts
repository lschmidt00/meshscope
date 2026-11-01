/**
 * Baum-Layout für den Mesh-Graphen (reine Funktion, ohne DOM).
 *
 * Ebenen nach Hops vom Master (oben → unten). Innerhalb einer Ebene erhält jeder Teilbaum
 * so viel Breite, wie er Blätter hat, damit sich Verbindungen nicht kreuzen. Nicht erreichbare
 * Knoten stehen in einer eigenen Zeile unten.
 */
import type { Topology, TopologyNode } from "../../api/types";

export interface Point {
  x: number;
  y: number;
}

export interface LayoutOptions {
  columnWidth: number;
  rowHeight: number;
}

const DEFAULTS: LayoutOptions = { columnWidth: 300, rowHeight: 230 };

export function layoutTopology(
  topology: Pick<Topology, "nodes" | "root_uid">,
  options: Partial<LayoutOptions> = {},
): Map<string, Point> {
  const { columnWidth, rowHeight } = { ...DEFAULTS, ...options };
  const children = new Map<string, TopologyNode[]>();
  for (const node of topology.nodes) {
    if (node.parent_uid) {
      const list = children.get(node.parent_uid) ?? [];
      list.push(node);
      children.set(node.parent_uid, list);
    }
  }
  for (const list of children.values()) list.sort(compareNodes);

  const positions = new Map<string, Point>();
  const widthCache = new Map<string, number>();
  const width = (uid: string): number => {
    const cached = widthCache.get(uid);
    if (cached !== undefined) return cached;
    const kids = children.get(uid) ?? [];
    const value = kids.length === 0 ? 1 : kids.reduce((sum, kid) => sum + width(kid.uid), 0);
    widthCache.set(uid, value);
    return value;
  };

  const place = (uid: string, left: number, depth: number, seen: Set<string>) => {
    if (seen.has(uid)) return;
    seen.add(uid);
    const span = width(uid);
    positions.set(uid, { x: (left + span / 2 - 0.5) * columnWidth, y: depth * rowHeight });
    let offset = left;
    for (const kid of children.get(uid) ?? []) {
      place(kid.uid, offset, depth + 1, seen);
      offset += width(kid.uid);
    }
  };

  const seen = new Set<string>();
  let maxDepth = 0;
  if (topology.root_uid) {
    place(topology.root_uid, 0, 0, seen);
    for (const node of topology.nodes) {
      if (seen.has(node.uid)) maxDepth = Math.max(maxDepth, node.hops ?? 0);
    }
  }
  const orphans = topology.nodes.filter((node) => !seen.has(node.uid)).sort(compareNodes);
  orphans.forEach((node, index) => {
    positions.set(node.uid, { x: index * columnWidth, y: (maxDepth + 1.5) * rowHeight });
  });
  return positions;
}

const KIND_ORDER = ["mesh_master", "mesh_repeater", "avm_router", "repeater", "powerline", "client"];

function compareNodes(a: TopologyNode, b: TopologyNode): number {
  const kind = KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind);
  if (kind !== 0) return kind;
  return (a.model ?? a.name ?? a.uid).localeCompare(b.model ?? b.name ?? b.uid, "de");
}
