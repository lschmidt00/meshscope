import { describe, expect, it } from "vitest";

import type { TopologyLink } from "../../api/types";
import { topology } from "../../test/fixtures";
import { linkStatus, scoreStatus, worst } from "./quality";

const base = topology.links.find((l) => l.is_backhaul)!;

function link(overrides: Partial<TopologyLink>): TopologyLink {
  return { ...base, placement_hint: null, ...overrides };
}

describe("linkStatus", () => {
  it("LAN ist immer gut", () => {
    expect(linkStatus(link({ medium: "lan", signal_dbm: -90, rate_ratio: 0.01 }))).toBe("good");
  });

  it.each([
    [-60, 0.9, "good"],
    [-70, 0.9, "warning"],
    [-79, 0.9, "serious"],
    [-85, 0.9, "critical"],
    [-60, 0.2, "serious"],
    [-60, 0.1, "critical"],
    [null, 0.5, "warning"],
  ] as const)("Signal %s dBm, Quote %s → %s", (signal, ratio, expected) => {
    expect(linkStatus(link({ medium: "wlan", signal_dbm: signal, rate_ratio: ratio }))).toBe(expected);
  });

  it("AVM „zu weit“ begrenzt auf schwach", () => {
    expect(linkStatus(link({ medium: "wlan", signal_dbm: -60, rate_ratio: 0.9, placement_hint: "too_far" }))).toBe(
      "serious",
    );
  });

  it("ohne Messwerte unbekannt", () => {
    expect(linkStatus(link({ medium: "wlan", signal_dbm: null, rate_ratio: null }))).toBe("unknown");
    expect(worst([])).toBe("unknown");
  });
});

describe("scoreStatus", () => {
  it.each([
    [null, "unknown"],
    [90, "good"],
    [75, "good"],
    [60, "warning"],
    [40, "serious"],
    [10, "critical"],
  ] as const)("%s → %s", (score, expected) => {
    expect(scoreStatus(score)).toBe(expected);
  });
});
