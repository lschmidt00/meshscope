/** PDF-Berichte: erzeugen (Zeitraum, Anonymisierung), herunterladen und löschen. */
import { useId, useState } from "react";

import { useApi } from "../../api/context";
import { useCreateReport, useDeleteReport, useReports } from "../../api/hooks";
import type { Report } from "../../api/types";
import { Button, ErrorBox, Spinner } from "../../shared/components/ui";
import { formatDateTime } from "../../shared/lib/labels";
import { saveFile } from "./saveFile";

export const PERIOD_OPTIONS = [7, 30, 90] as const;

export function ReportsCard({ networkId }: { networkId: number }) {
  const api = useApi();
  const reports = useReports(networkId);
  const create = useCreateReport(networkId);
  const remove = useDeleteReport(networkId);
  const [periodDays, setPeriodDays] = useState<number>(30);
  const [anonymize, setAnonymize] = useState(false);
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const [downloading, setDownloading] = useState<number | null>(null);
  const ids = { period: useId(), anonymize: useId() };

  const download = async (report: Report) => {
    setDownloadError(null);
    setDownloading(report.id);
    try {
      saveFile(await api.downloadReport(report));
    } catch (error) {
      setDownloadError(error);
    } finally {
      setDownloading(null);
    }
  };

  const submit = () => {
    create.mutate(
      { period_days: periodDays, anonymize },
      { onSuccess: (report) => void download(report) },
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor={ids.period} className="text-sm font-medium">
            Zeitraum
          </label>
          <select
            id={ids.period}
            value={periodDays}
            onChange={(e) => setPeriodDays(Number(e.target.value))}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 text-sm"
          >
            {PERIOD_OPTIONS.map((days) => (
              <option key={days} value={days}>
                letzte {days} Tage
              </option>
            ))}
          </select>
        </div>
        <label htmlFor={ids.anonymize} className="flex items-center gap-2 py-2 text-sm">
          <input
            id={ids.anonymize}
            type="checkbox"
            checked={anonymize}
            onChange={(e) => setAnonymize(e.target.checked)}
          />
          Anonymisieren (zum Weitergeben)
        </label>
        <Button variant="primary" onClick={submit} disabled={create.isPending}>
          {create.isPending ? "Erstelle PDF …" : "PDF-Bericht erstellen"}
        </Button>
      </div>
      <p className="text-xs text-[var(--text-muted)]">
        Enthält Health-Score, Verlauf, Empfehlungen, Standortberatung und alle Mesh-Geräte.
        Anonymisiert: ohne MAC-Adressen, mit gekürzten IP-Adressen und ersetzten Gerätenamen.
      </p>
      {create.isError && <ErrorBox error={create.error} title="Bericht konnte nicht erstellt werden" />}
      {downloadError !== null && <ErrorBox error={downloadError} title="Download fehlgeschlagen" />}
      {remove.isError && <ErrorBox error={remove.error} title="Löschen fehlgeschlagen" />}

      {reports.isPending && <Spinner />}
      {reports.isError && <ErrorBox error={reports.error} />}
      {reports.data && reports.data.length === 0 && (
        <p className="text-sm text-[var(--text-secondary)]">Noch keine Berichte erstellt.</p>
      )}
      {reports.data && reports.data.length > 0 && (
        <ul className="flex flex-col divide-y divide-[var(--border)]" aria-label="Erstellte Berichte">
          {reports.data.map((report) => (
            <li key={report.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
              <div className="text-sm">
                <span className="font-medium">{formatDateTime(report.created_at)}</span>
                <span className="ml-2 text-[var(--text-secondary)]">
                  {periodText(report)} · {formatSize(report.size_bytes)}
                  {report.anonymized && " · anonymisiert"}
                </span>
              </div>
              <div className="flex gap-2">
                <Button
                  onClick={() => void download(report)}
                  disabled={downloading === report.id}
                  aria-label={`Bericht vom ${formatDateTime(report.created_at)} herunterladen`}
                >
                  {downloading === report.id ? "Lade …" : "Herunterladen"}
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => remove.mutate(report.id)}
                  disabled={remove.isPending}
                  aria-label={`Bericht vom ${formatDateTime(report.created_at)} löschen`}
                >
                  Löschen
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function periodText(report: Report): string {
  const days = Math.round(
    (Date.parse(report.period_end) - Date.parse(report.period_start)) / 86_400_000,
  );
  return days === 1 ? "1 Tag" : `${days} Tage`;
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
}
