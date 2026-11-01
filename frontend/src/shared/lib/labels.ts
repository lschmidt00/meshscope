/** Deutsche Anzeigetexte für Enum-Werte der API. */
import type {
  Grade,
  HealthCategory,
  Medium,
  NodeKind,
  PlacementVerdict,
  Priority,
  RecommendationStatus,
  WifiBand,
} from "../../api/types";

export const nodeKindLabel: Record<NodeKind, string> = {
  mesh_master: "Mesh Master",
  mesh_repeater: "Mesh Repeater",
  avm_router: "FRITZ!Box (ohne Mesh)",
  repeater: "Repeater (ohne Mesh)",
  powerline: "Powerline",
  client: "Gerät",
};

export const bandLabel: Record<WifiBand, string> = {
  "2.4GHz": "2,4 GHz",
  "5GHz": "5 GHz",
  "6GHz": "6 GHz",
};

export const mediumLabel: Record<Medium, string> = {
  lan: "LAN",
  wlan: "WLAN",
  plc: "Powerline",
  unknown: "unbekannt",
};

export const categoryLabel: Record<HealthCategory, string> = {
  signal: "Signalqualität",
  stability: "Mesh-Stabilität",
  channel: "Kanalbelegung",
  interference: "Interferenzen",
  load: "Auslastung",
  roaming: "Roaming",
};

export const priorityLabel: Record<Priority, string> = {
  critical: "Kritisch",
  high: "Hoch",
  medium: "Mittel",
  low: "Niedrig",
  info: "Hinweis",
};

export const statusLabel: Record<RecommendationStatus, string> = {
  open: "Offen",
  done: "Erledigt",
  dismissed: "Verworfen",
  resolved: "Automatisch erledigt",
};

export const verdictLabel: Record<PlacementVerdict, string> = {
  keep: "Standort beibehalten",
  move_closer: "Näher heranstellen",
  move_away: "Weiter weg stellen",
  use_wired: "Per Kabel/Powerline anbinden",
  wired: "Kabelgebunden",
};

export const gradeText: Record<Grade, string> = {
  A: "sehr gut",
  B: "gut",
  C: "befriedigend",
  D: "verbesserungswürdig",
  F: "kritisch",
};

const numberFormat = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 1 });
const dateTimeFormat = new Intl.DateTimeFormat("de-DE", {
  dateStyle: "short",
  timeStyle: "short",
});

export function formatNumber(value: number): string {
  return numberFormat.format(value);
}

export function formatDateTime(iso: string): string {
  return dateTimeFormat.format(new Date(iso));
}

export function formatRate(mbps: number | null | undefined): string {
  return mbps === null || mbps === undefined ? "?" : `${Math.round(mbps)}`;
}
