/** Aufbereitung von Zeitreihen für das Verlaufsdiagramm (reine Funktionen). */
import type { MetricCatalog, Series } from "../../api/types";

export const MAX_SERIES = 8;

export interface ChartRow {
  time: number;
  [subjectKey: string]: number;
}

/** Führt mehrere Serien zu Zeilen je Zeitpunkt zusammen (fehlende Werte bleiben leer). */
export function mergeSeries(series: Series[]): ChartRow[] {
  const rows = new Map<number, ChartRow>();
  for (const item of series) {
    for (const point of item.points) {
      const time = Date.parse(point.ts);
      const row = rows.get(time) ?? { time };
      row[item.subject_key] = point.value;
      rows.set(time, row);
    }
  }
  return [...rows.values()].sort((a, b) => a.time - b.time);
}

/**
 * Feste Farbzuordnung je Subjekt: Position in der (nach Namen sortierten) Katalogliste.
 * So behält ein Gerät seine Farbe, auch wenn Zeitraum oder Auswahl andere Serien ausblenden.
 */
export function colorSlots(catalog: MetricCatalog | undefined): Map<string, number> {
  const slots = new Map<string, number>();
  catalog?.subjects.forEach((subject, index) => slots.set(subject.subject_key, index % MAX_SERIES));
  return slots;
}

export function seriesColor(slot: number): string {
  return `var(--series-${slot + 1})`;
}

export function formatValue(value: number, unit: string): string {
  const rounded = Math.abs(value) >= 100 ? Math.round(value) : Math.round(value * 10) / 10;
  const text = new Intl.NumberFormat("de-DE").format(rounded);
  return unit ? `${text} ${unit}` : text;
}

export interface SeriesSummary {
  subjectKey: string;
  label: string;
  latest: number | null;
  min: number | null;
  max: number | null;
  count: number;
}

/** Kennzahlen je Serie für die Tabellenansicht. */
export function summarize(series: Series[]): SeriesSummary[] {
  return series.map((item) => {
    const values = item.points.map((p) => p.value);
    return {
      subjectKey: item.subject_key,
      label: item.label,
      latest: values.length ? (values[values.length - 1] ?? null) : null,
      min: values.length ? Math.min(...values) : null,
      max: values.length ? Math.max(...values) : null,
      count: values.length,
    };
  });
}
