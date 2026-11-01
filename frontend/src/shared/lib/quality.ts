/** Einstufung von Verbindungen in Statusstufen (reservierte Statusfarben + Text). */
import type { TopologyLink } from "../../api/types";

export type Status = "good" | "warning" | "serious" | "critical" | "unknown";

export const statusText: Record<Status, string> = {
  good: "gut",
  warning: "mäßig",
  serious: "schwach",
  critical: "kritisch",
  unknown: "unbekannt",
};

export const statusColorVar: Record<Status, string> = {
  good: "var(--status-good)",
  warning: "var(--status-warning)",
  serious: "var(--status-serious)",
  critical: "var(--status-critical)",
  unknown: "var(--axis)",
};

/**
 * Qualität einer Verbindung.
 * LAN ist immer gut; bei WLAN entscheidet das Schlechtere aus Signal und Ratenquote,
 * eine AVM-Bewertung „zu weit entfernt“ begrenzt auf „schwach“.
 */
export function linkStatus(link: TopologyLink): Status {
  if (link.medium === "lan") return "good";
  const levels: Status[] = [];
  if (link.signal_dbm !== null) {
    levels.push(
      link.signal_dbm >= -67 ? "good" : link.signal_dbm >= -75 ? "warning" : link.signal_dbm >= -82 ? "serious" : "critical",
    );
  }
  if (link.rate_ratio !== null) {
    levels.push(
      link.rate_ratio >= 0.6 ? "good" : link.rate_ratio >= 0.35 ? "warning" : link.rate_ratio >= 0.15 ? "serious" : "critical",
    );
  }
  if (link.placement_hint === "too_far") levels.push("serious");
  return worst(levels);
}

const ORDER: Status[] = ["good", "warning", "serious", "critical"];

export function worst(levels: Status[]): Status {
  if (levels.length === 0) return "unknown";
  return levels.reduce((a, b) => (ORDER.indexOf(b) > ORDER.indexOf(a) ? b : a));
}

/** Statusstufe eines 0–100-Scores (für Kategorien und Gesamtwert). */
export function scoreStatus(score: number | null): Status {
  if (score === null) return "unknown";
  if (score >= 75) return "good";
  if (score >= 60) return "warning";
  if (score >= 40) return "serious";
  return "critical";
}
