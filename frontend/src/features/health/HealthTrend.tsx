/** Verlauf des Gesamtscores (eine Linie, Fadenkreuz + Tooltip, Achse 0–100). */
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

import type { HealthScoreSummary } from "../../api/types";
import { formatDateTime, formatNumber } from "../../shared/lib/labels";

interface Point {
  time: number;
  total: number;
  grade: string;
}

export function toTrendPoints(items: HealthScoreSummary[]): Point[] {
  return items
    .map((item) => ({ time: Date.parse(item.computed_at), total: item.total, grade: item.grade }))
    .sort((a, b) => a.time - b.time);
}

const tickFormat = new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function TrendTooltip({ active, payload }: TooltipContentProps<ValueType, NameType>) {
  const point = payload?.[0]?.payload as Point | undefined;
  if (!active || !point) return null;
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 text-xs shadow">
      <p className="text-[var(--text-muted)]">{formatDateTime(new Date(point.time).toISOString())}</p>
      <p className="mt-1 font-semibold text-[var(--text-primary)]">
        {formatNumber(point.total)} Punkte · Note {point.grade}
      </p>
    </div>
  );
}

export function HealthTrend({ items }: { items: HealthScoreSummary[] }) {
  const points = toTrendPoints(items);
  if (points.length < 2) {
    return (
      <p className="text-sm text-[var(--text-secondary)]">
        Der Verlauf erscheint ab der zweiten Analyse.
      </p>
    );
  }
  return (
    <div className="h-48" role="img" aria-label={`Verlauf des Health-Scores über ${points.length} Analysen`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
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
            domain={[0, 100]}
            ticks={[0, 25, 50, 75, 100]}
            stroke="var(--axis)"
            tick={{ fill: "var(--text-muted)", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
          />
          <Tooltip
            content={TrendTooltip}
            cursor={{ stroke: "var(--axis)", strokeWidth: 1 }}
          />
          <Line
            type="monotone"
            dataKey="total"
            stroke="var(--series-1)"
            strokeWidth={2}
            dot={{ r: 4, strokeWidth: 2, stroke: "var(--surface-1)", fill: "var(--series-1)" }}
            activeDot={{ r: 5, strokeWidth: 2, stroke: "var(--surface-1)" }}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
