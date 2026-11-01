/** Offene Empfehlungen mit Handlungsschritten; als erledigt markieren oder verwerfen. */
import { useState } from "react";

import { useSetRecommendationStatus } from "../../api/hooks";
import type { Priority, Recommendation, RecommendationStatus } from "../../api/types";
import { Button, ErrorBox, StatusBadge } from "../../shared/components/ui";
import { categoryLabel, formatNumber, priorityLabel } from "../../shared/lib/labels";
import type { Status } from "../../shared/lib/quality";

const priorityStatus: Record<Priority, Status> = {
  critical: "critical",
  high: "serious",
  medium: "warning",
  low: "unknown",
  info: "unknown",
};

export function RecommendationList({
  networkId,
  recommendations,
}: {
  networkId: number;
  recommendations: Recommendation[];
}) {
  const mutation = useSetRecommendationStatus(networkId);
  if (recommendations.length === 0) {
    return (
      <p className="text-sm text-[var(--text-secondary)]">
        Keine offenen Empfehlungen – das Mesh ist gut eingerichtet.
      </p>
    );
  }
  const update = (id: number, status: RecommendationStatus) => mutation.mutate({ id, status });
  return (
    <div className="flex flex-col gap-3">
      {mutation.isError && <ErrorBox error={mutation.error} title="Status konnte nicht gespeichert werden" />}
      <ol className="flex flex-col gap-3" aria-label="Empfehlungen">
        {recommendations.map((recommendation, index) => (
          <RecommendationItem
            key={recommendation.id}
            index={index + 1}
            recommendation={recommendation}
            busy={mutation.isPending && mutation.variables?.id === recommendation.id}
            onStatus={update}
          />
        ))}
      </ol>
    </div>
  );
}

function RecommendationItem({
  index,
  recommendation: r,
  busy,
  onStatus,
}: {
  index: number;
  recommendation: Recommendation;
  busy: boolean;
  onStatus: (id: number, status: RecommendationStatus) => void;
}) {
  const [open, setOpen] = useState(index === 1);
  return (
    <li className="rounded-lg border border-[var(--border)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-3">
            <StatusBadge status={priorityStatus[r.priority]} label={priorityLabel[r.priority]} />
            <span className="text-xs text-[var(--text-muted)]">{categoryLabel[r.category]}</span>
            {r.expected_gain_points !== null && r.expected_gain_points > 0 && (
              <span className="text-xs font-medium text-[var(--success-text)]">
                +{formatNumber(r.expected_gain_points)} Punkte (geschätzt)
              </span>
            )}
          </div>
          <h3 className="mt-1 font-medium">
            {index}. {r.title}
          </h3>
        </div>
        <div className="flex gap-2">
          <Button onClick={() => onStatus(r.id, "done")} disabled={busy}>
            ✓ Erledigt
          </Button>
          <Button variant="ghost" onClick={() => onStatus(r.id, "dismissed")} disabled={busy}>
            Verwerfen
          </Button>
        </div>
      </div>
      <button
        type="button"
        className="mt-2 text-xs text-[var(--series-1)] hover:underline"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? "Details ausblenden" : "Details und Schritte anzeigen"}
      </button>
      {open && (
        <div className="mt-2 text-sm">
          <p className="text-[var(--text-secondary)]">{r.description}</p>
          <ul className="mt-2 list-disc pl-5">
            {r.actions.map((action) => (
              <li key={action} className="mt-1">
                {action}
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}
