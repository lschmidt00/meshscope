import { describe, expect, it } from "vitest";

import { formatDateTime, formatNumber, formatRate } from "./labels";

describe("Formatierung", () => {
  it("nutzt deutsche Zahlen", () => {
    expect(formatNumber(85)).toBe("85");
    expect(formatNumber(83.03)).toBe("83");
    expect(formatNumber(94.17)).toBe("94,2");
  });

  it("formatiert Raten und Zeitpunkte", () => {
    expect(formatRate(null)).toBe("?");
    expect(formatRate(389.6)).toBe("390");
    expect(formatDateTime("2026-11-01T12:00:00Z")).toMatch(/\d{2}\.\d{2}\.\d{2}/);
  });
});
