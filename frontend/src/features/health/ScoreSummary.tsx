/** Gesamtscore als Kennzahl (Stat-Tile) mit Note, Datenabdeckung und Zeitpunkt. */
import type { HealthScore } from "../../api/types";
import { StatusBadge } from "../../shared/components/ui";
import { formatDateTime, formatNumber, gradeText } from "../../shared/lib/labels";
import { scoreStatus } from "../../shared/lib/quality";

export function ScoreSummary({ score }: { score: HealthScore }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-[var(--text-secondary)]">Health-Score</p>
      <p className="flex items-baseline gap-3">
        <span className="text-6xl font-semibold leading-none" data-testid="health-total">
          {formatNumber(score.total)}
        </span>
        <span className="text-lg text-[var(--text-secondary)]">/ 100</span>
      </p>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="rounded-md border border-[var(--border)] px-2 py-0.5 font-semibold">
          Note {score.grade}
        </span>
        <StatusBadge status={scoreStatus(score.total)} label={gradeText[score.grade]} />
      </div>
      <p className="text-xs text-[var(--text-muted)]">
        Datenabdeckung {Math.round(score.coverage * 100)} % · berechnet {formatDateTime(score.computed_at)}
      </p>
    </div>
  );
}
