/**
 * Verlauf beliebiger Messwerte: Metrik und Zeitraum wählen, je Gerät/Verbindung eine Linie.
 * Filter stehen in einer Zeile über dem Diagramm; Fadenkreuz-Tooltip zeigt alle Werte.
 */
import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  type TooltipContentProps,
  XAxis,
  YAxis,
} from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

import { type RangeKey, useMeasurementCatalog, useSeries } from "../../api/hooks";
import type { MetricCatalog, Series } from "../../api/types";
import { ErrorBox, Spinner } from "../../shared/components/ui";
import { formatDateTime } from "../../shared/lib/labels";
import { colorSlots, formatValue, MAX_SERIES, mergeSeries, seriesColor, summarize } from "./chartData";

const RANGES: { key: RangeKey; label: string }[] = [
  { key: "24h", label: "24 Stunden" },
  { key: "7d", label: "7 Tage" },
  { key: "30d", label: "30 Tage" },
];

const tickFormat = new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

export function HistoryChart({ networkId }: { networkId: number }) {
  const catalog = useMeasurementCatalog(networkId);
  const [metric, setMetric] = useState<string | null>(null);
  const [range, setRange] = useState<RangeKey>("24h");
  const [subject, setSubject] = useState<string | undefined>(undefined);
  const [asTable, setAsTable] = useState(false);

  const items = catalog.data ?? [];
  const selected = items.find((item) => item.metric === metric) ?? items[0];
  const tooMany = (selected?.subjects.length ?? 0) > MAX_SERIES;
  const subjectKey = tooMany ? (subject ?? selected?.subjects[0]?.subject_key) : undefined;
  const series = useSeries(networkId, selected?.metric ?? null, range, subjectKey);

  if (catalog.isPending) return <Spinner />;
  if (catalog.isError) return <ErrorBox error={catalog.error} />;
  if (!selected) {
    return (
      <p className="text-sm text-[var(--text-secondary)]">
        Noch keine Messwerte. Sie entstehen bei jeder Analyse und automatisch im eingestellten
        Intervall.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Filter">
        <select
          aria-label="Messwert"
          className="rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm"
          value={selected.metric}
          onChange={(e) => {
            setMetric(e.target.value);
            setSubject(undefined);
          }}
        >
          {items.map((item) => (
            <option key={item.metric} value={item.metric}>
              {item.label}
            </option>
          ))}
        </select>
        {tooMany && (
          <select
            aria-label="Gerät"
            className="rounded-lg border border-[var(--border)] bg-transparent px-2 py-1.5 text-sm"
            value={subjectKey}
            onChange={(e) => setSubject(e.target.value)}
          >
            {selected.subjects.map((s) => (
              <option key={s.subject_key} value={s.subject_key}>
                {s.label}
              </option>
            ))}
          </select>
        )}
        <div className="inline-flex rounded-lg border border-[var(--border)] p-0.5" aria-label="Zeitraum">
          {RANGES.map((option) => (
            <button
              key={option.key}
              type="button"
              aria-pressed={range === option.key}
              onClick={() => setRange(option.key)}
              className={`rounded-md px-2.5 py-1 text-xs ${
                range === option.key
                  ? "bg-[var(--series-1)] text-white"
                  : "text-[var(--text-secondary)] hover:bg-black/5 dark:hover:bg-white/5"
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="text-xs text-[var(--series-1)] hover:underline"
          aria-pressed={asTable}
          onClick={() => setAsTable((value) => !value)}
        >
          {asTable ? "Als Diagramm anzeigen" : "Als Tabelle anzeigen"}
        </button>
      </div>
      {series.isError && <ErrorBox error={series.error} />}
      {series.isPending ? (
        <Spinner />
      ) : (
        series.data &&
        (asTable ? (
          <SeriesTable series={series.data} unit={selected.unit} />
        ) : (
          <SeriesChart catalog={selected} series={series.data} />
        ))
      )}
    </div>
  );
}

function SeriesChart({ catalog, series }: { catalog: MetricCatalog; series: Series[] }) {
  const rows = useMemo(() => mergeSeries(series), [series]);
  const slots = useMemo(() => colorSlots(catalog), [catalog]);
  const unit = catalog.unit;
  const multi = series.length > 1;
  const directLabels = multi && series.length <= 4;

  if (rows.length === 0) {
    return <p className="text-sm text-[var(--text-secondary)]">Keine Messwerte im gewählten Zeitraum.</p>;
  }

  const lastIndex = rows.length - 1;
  return (
    <div className="flex flex-col gap-2">
      {multi && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--text-secondary)]" aria-label="Legende">
          {series.map((item) => (
            <li key={item.subject_key} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden
                className="h-0.5 w-4 rounded"
                style={{ background: seriesColor(slots.get(item.subject_key) ?? 0) }}
              />
              {item.label}
            </li>
          ))}
        </ul>
      )}
    <div
      className="h-72"
      role="img"
      aria-label={`${catalog.label} – ${series.length} Serie(n), ${rows.length} Zeitpunkte`}
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 8, right: directLabels ? 150 : 16, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis
            dataKey="time"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(value: number) => tickFormat.format(value)}
            stroke="var(--axis)"
            tick={{ fill: "var(--text-muted)", fontSize: 11 }}
            tickLine={false}
          />
          <YAxis
            stroke="var(--axis)"
            tick={{ fill: "var(--text-muted)", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            width={56}
            domain={["auto", "auto"]}
            tickFormatter={(value: number) => formatValue(value, unit)}
          />
          <Tooltip
            content={(props) => <HistoryTooltip {...props} series={series} unit={unit} />}
            cursor={{ stroke: "var(--axis)", strokeWidth: 1 }}
          />
          {series.map((item) => {
            const color = seriesColor(slots.get(item.subject_key) ?? 0);
            return (
              <Line
                key={item.subject_key}
                name={item.label}
                type="linear"
                dataKey={item.subject_key}
                stroke={color}
                strokeWidth={2}
                dot={rows.length <= 24 ? { r: 4, strokeWidth: 2, stroke: "var(--surface-1)", fill: color } : false}
                activeDot={{ r: 5, strokeWidth: 2, stroke: "var(--surface-1)" }}
                connectNulls
                isAnimationActive={false}
                {...(directLabels
                  ? {
                      label: ({ index, x, y }: { index?: number; x?: number | string; y?: number | string }) =>
                        index === lastIndex ? (
                          <text x={Number(x) + 8} y={Number(y) + 4} fontSize={11} fill="var(--text-secondary)">
                            {item.label}
                          </text>
                        ) : null,
                    }
                  : {})}
              />
            );
          })}
        </LineChart>
      </ResponsiveContainer>
    </div>
    </div>
  );
}

function SeriesTable({ series, unit }: { series: Series[]; unit: string }) {
  const rows = summarize(series);
  const show = (value: number | null) => (value === null ? "–" : formatValue(value, unit));
  return (
    <table className="w-full text-sm" aria-label="Messwerte als Tabelle">
      <thead className="text-left text-xs text-[var(--text-muted)]">
        <tr className="border-b border-[var(--border)]">
          <th className="py-2 font-normal">Gerät / Verbindung</th>
          <th className="py-2 text-right font-normal">Aktuell</th>
          <th className="py-2 text-right font-normal">Minimum</th>
          <th className="py-2 text-right font-normal">Maximum</th>
          <th className="py-2 text-right font-normal">Messungen</th>
        </tr>
      </thead>
      <tbody className="tabular">
        {rows.map((row) => (
          <tr key={row.subjectKey} className="border-b border-[var(--border)] last:border-0">
            <td className="py-2">{row.label}</td>
            <td className="py-2 text-right font-medium">{show(row.latest)}</td>
            <td className="py-2 text-right">{show(row.min)}</td>
            <td className="py-2 text-right">{show(row.max)}</td>
            <td className="py-2 text-right text-[var(--text-secondary)]">{row.count}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function HistoryTooltip({
  active,
  payload,
  label,
  series,
  unit,
}: TooltipContentProps<ValueType, NameType> & { series: Series[]; unit: string }) {
  if (!active || !payload?.length || typeof label !== "number") return null;
  const names = new Map(series.map((s) => [s.subject_key, s.label]));
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 text-xs shadow">
      <p className="text-[var(--text-muted)]">{formatDateTime(new Date(label).toISOString())}</p>
      <ul className="mt-1">
        {payload.map((entry) => (
          <li key={String(entry.dataKey)} className="flex items-center justify-between gap-4">
            <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
              <span aria-hidden className="h-0.5 w-3" style={{ background: entry.color }} />
              {names.get(String(entry.dataKey)) ?? String(entry.dataKey)}
            </span>
            <span className="tabular font-medium text-[var(--text-primary)]">
              {formatValue(Number(entry.value), unit)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
