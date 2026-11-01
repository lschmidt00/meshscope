/**
 * Teilbewertungen als horizontale Balken (eine Serie, eine Farbe, Werte direkt beschriftet).
 * Hover/Fokus zeigt Erklärung, Gewicht und Datenabdeckung.
 */
import type { ScoreComponent } from "../../api/types";
import { categoryLabel, formatNumber } from "../../shared/lib/labels";

export function CategoryBars({ components }: { components: ScoreComponent[] }) {
  return (
    <ul className="flex flex-col gap-3" aria-label="Teilbewertungen">
      {components.map((component) => (
        <li key={component.category} className="group relative">
          <div
            tabIndex={0}
            className="grid grid-cols-[9rem_1fr_3rem] items-center gap-3 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-[var(--series-1)]"
            aria-describedby={`tip-${component.category}`}
          >
            <span className="text-sm">{categoryLabel[component.category]}</span>
            <span className="relative h-2 rounded-full bg-[var(--grid)]" aria-hidden>
              {component.score !== null && (
                <span
                  className="absolute inset-y-0 left-0 rounded-full bg-[var(--series-1)]"
                  style={{ width: `${Math.max(component.score, 1.5)}%` }}
                />
              )}
            </span>
            <span className="tabular text-right text-sm font-medium">
              {component.score === null ? "–" : formatNumber(component.score)}
            </span>
          </div>
          <div
            id={`tip-${component.category}`}
            role="tooltip"
            className="pointer-events-none absolute left-36 top-7 z-10 hidden w-80 rounded-lg border border-[var(--border)] bg-[var(--surface-1)] p-3 text-xs shadow-lg group-hover:block group-focus-within:block"
          >
            <p className="font-semibold">{categoryLabel[component.category]}</p>
            <p className="mt-1 text-[var(--text-secondary)]">{component.explanation}</p>
            <p className="mt-2 text-[var(--text-muted)]">
              Gewicht {Math.round(component.weight * 100)} % · Datenabdeckung{" "}
              {Math.round(component.coverage * 100)} %
              {component.score === null && " · keine Daten"}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}
