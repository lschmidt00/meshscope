/** Status der automatischen Messung (Intervall, letzter und nächster Lauf, Fehler). */
import { useMonitoringStatus } from "../../api/hooks";
import { StatusBadge } from "../../shared/components/ui";

const timeFormat = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit" });

export function MonitoringBadge({ networkId }: { networkId: number }) {
  const status = useMonitoringStatus();
  if (!status.data) return null;
  const data = status.data;
  if (!data.enabled) {
    return <StatusBadge status="unknown" label="Automatische Messung aus" />;
  }
  const result = data.results.find((r) => r.network_id === networkId);
  const parts = [`Automatische Messung alle ${data.interval_minutes} min`];
  if (result) parts.push(`zuletzt ${timeFormat.format(new Date(result.finished_at))}`);
  if (data.running) parts.push("läuft gerade …");
  else if (data.next_run_at) parts.push(`nächste ${timeFormat.format(new Date(data.next_run_at))}`);
  return (
    <div className="flex flex-col items-end gap-0.5">
      <StatusBadge status={result && !result.ok ? "serious" : "good"} label={parts.join(" · ")} />
      {result && !result.ok && (
        <span className="text-xs text-[var(--text-muted)]">Letzte Messung fehlgeschlagen: {result.message}</span>
      )}
    </div>
  );
}
