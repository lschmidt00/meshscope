/** Standortberatung je Repeater. */
import type { PlacementAdvice, PlacementVerdict } from "../../api/types";
import { StatusBadge } from "../../shared/components/ui";
import { bandLabel, verdictLabel } from "../../shared/lib/labels";
import type { Status } from "../../shared/lib/quality";

const verdictStatus: Record<PlacementVerdict, Status> = {
  keep: "good",
  wired: "good",
  move_closer: "serious",
  use_wired: "serious",
  move_away: "warning",
};

const hintText = { ok: "ok", too_far: "zu weit", too_close: "zu nah" } as const;

export function PlacementCards({ advice }: { advice: PlacementAdvice[] }) {
  if (advice.length === 0) {
    return <p className="text-sm text-[var(--text-secondary)]">Keine Repeater im Mesh.</p>;
  }
  return (
    <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label="Standortberatung">
      {advice.map((item) => (
        <li key={item.node_uid} className="rounded-lg border border-[var(--border)] p-4">
          <p className="font-medium">{item.node_label}</p>
          <div className="mt-1">
            <StatusBadge status={verdictStatus[item.verdict]} label={verdictLabel[item.verdict]} />
          </div>
          {item.bands.length > 0 && (
            <table className="mt-3 w-full text-xs">
              <thead className="text-[var(--text-muted)]">
                <tr>
                  <th className="text-left font-normal">Band</th>
                  <th className="text-right font-normal">Signal</th>
                  <th className="text-right font-normal">Rate</th>
                  <th className="text-right font-normal">FRITZ!Box</th>
                </tr>
              </thead>
              <tbody className="tabular">
                {item.bands.map((band) => (
                  <tr key={band.band}>
                    <td>{bandLabel[band.band]}</td>
                    <td className="text-right">{band.signal_dbm !== null ? `${band.signal_dbm} dBm` : "–"}</td>
                    <td className="text-right">
                      {band.rate_ratio !== null ? `${Math.round(band.rate_ratio * 100)} %` : "–"}
                    </td>
                    <td className="text-right">{band.avm_hint ? hintText[band.avm_hint] : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="mt-3 text-sm text-[var(--text-secondary)]">{item.explanation}</p>
        </li>
      ))}
    </ul>
  );
}
