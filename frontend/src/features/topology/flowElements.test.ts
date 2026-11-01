import { describe, expect, it } from "vitest";

import { topology } from "../../test/fixtures";
import { buildFlowElements, linkLabel } from "./flowElements";

describe("buildFlowElements (reales Netz)", () => {
  it("zeigt ohne Geräte nur die Infrastruktur und zählt Geräte am Knoten", () => {
    const { nodes, edges } = buildFlowElements(topology, { showClients: false });
    expect(nodes.map((n) => n.data.node.model).sort()).toEqual([
      "FRITZ!Box 6690 Cable",
      "FRITZ!Box 7490",
      "FRITZ!Repeater 2400",
      "FRITZ!WLAN Repeater 1750E",
    ]);
    const master = nodes.find((n) => n.data.node.kind === "mesh_master")!;
    expect(master.data.clientCount).toBe(8);
    expect(edges).toHaveLength(6); // 3 Repeater × 2 Bänder
    expect(edges.filter((e) => e.data!.primary)).toHaveLength(3);
    expect(edges.every((e) => e.label === undefined)).toBe(true); // Daten stehen in den Karten
    expect(new Set(edges.map((e) => e.sourceHandle))).toEqual(new Set(["primary", "extra"]));
  });

  it("kennzeichnet schwache und zusätzliche Bänder", () => {
    const { edges } = buildFlowElements(topology, { showClients: false });
    const repeater = topology.nodes.find((n) => n.model === "FRITZ!Repeater 2400")!;
    const bands = edges.filter((e) => e.target === repeater.uid);
    const fiveGhz = bands.find((e) => e.data!.link.band === "5GHz")!;
    expect(fiveGhz.data!.status).toBe("serious"); // −79 dBm, AVM „zu weit“
    const secondary = bands.find((e) => !e.data!.primary)!;
    expect(secondary.style?.strokeDasharray).toBe("6 4");
  });

  it("fasst die Anbindung je Band in der Repeater-Karte zusammen", () => {
    const { nodes } = buildFlowElements(topology, { showClients: false });
    const repeater = nodes.find((n) => n.data.node.model === "FRITZ!Repeater 2400")!;
    expect(repeater.data.uplinks).toEqual([
      expect.objectContaining({ label: "5 GHz", rate: "293/1733 Mbit/s", signal: "-79 dBm", status: "serious", primary: true }),
      expect.objectContaining({ label: "2,4 GHz", signal: "-60 dBm", status: "good", primary: false }),
    ]);
    const master = nodes.find((n) => n.data.node.kind === "mesh_master")!;
    expect(master.data.uplinks).toEqual([]);
  });

  it("zeigt mit Geräten auch Client-Verbindungen", () => {
    const { nodes, edges } = buildFlowElements(topology, { showClients: true });
    expect(nodes.length).toBeGreaterThan(4);
    expect(edges.some((e) => !e.data!.link.is_backhaul)).toBe(true);
    expect(nodes.every((n) => n.data.clientCount === 0)).toBe(true);
    expect(nodes.filter((n) => n.data.node.kind === "client").every((n) => n.data.uplinks.length === 0)).toBe(true);
  });

  it("beschriftet Verbindungen kompakt", () => {
    const link = topology.links.find((l) => l.band === "5GHz" && l.signal_dbm === -79)!;
    expect(linkLabel(link)).toBe("5 GHz · 293/1733 Mbit/s · -79 dBm");
    expect(linkLabel({ ...link, band: null, medium: "lan", rate_rx_mbps: null, max_rate_rx_mbps: null, signal_dbm: null })).toBe(
      "LAN",
    );
  });
});
