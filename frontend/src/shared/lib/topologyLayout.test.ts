import { describe, expect, it } from "vitest";

import type { TopologyNode } from "../../api/types";
import { topology } from "../../test/fixtures";
import { layoutTopology } from "./topologyLayout";

function node(uid: string, parent: string | null, hops: number | null, kind: TopologyNode["kind"] = "mesh_repeater"): TopologyNode {
  return { ...topology.nodes[0]!, uid, parent_uid: parent, hops, kind, model: uid, name: uid };
}

describe("layoutTopology", () => {
  it("ordnet Ebenen nach Hops und zentriert Eltern über ihren Kindern", () => {
    const nodes = [node("m", null, 0, "mesh_master"), node("a", "m", 1), node("b", "m", 1), node("a1", "a", 2), node("a2", "a", 2)];
    const pos = layoutTopology({ nodes, root_uid: "m" }, { columnWidth: 100, rowHeight: 50 });
    expect(pos.get("m")).toEqual({ x: 100, y: 0 });
    expect(pos.get("a")).toEqual({ x: 50, y: 50 });
    expect(pos.get("b")).toEqual({ x: 200, y: 50 });
    expect(pos.get("a1")).toEqual({ x: 0, y: 100 });
    expect(pos.get("a2")).toEqual({ x: 100, y: 100 });
  });

  it("legt nicht erreichbare Knoten unter den Baum", () => {
    const nodes = [node("m", null, 0, "mesh_master"), node("x", null, null)];
    const pos = layoutTopology({ nodes, root_uid: "m" }, { columnWidth: 100, rowHeight: 50 });
    expect(pos.get("x")!.y).toBeGreaterThan(pos.get("m")!.y);
  });

  it("platziert alle Knoten des realen Netzes ohne Überlappung", () => {
    const pos = layoutTopology(topology);
    expect(pos.size).toBe(topology.nodes.length);
    const keys = new Set([...pos.values()].map((p) => `${p.x}/${p.y}`));
    expect(keys.size).toBe(topology.nodes.length);
  });

  it("funktioniert ohne Wurzel", () => {
    const pos = layoutTopology({ nodes: [node("a", null, null)], root_uid: null });
    expect(pos.get("a")).toBeDefined();
  });
});
