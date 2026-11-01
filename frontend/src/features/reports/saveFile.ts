/** Speichert eine heruntergeladene Datei über den Download-Mechanismus des Browsers/WebViews. */
import type { DownloadedFile } from "../../api/client";

export function saveFile({ blob, filename }: DownloadedFile, doc: Document = document): void {
  const url = URL.createObjectURL(blob);
  try {
    const anchor = doc.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.rel = "noopener";
    anchor.style.display = "none";
    doc.body.append(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    // Der Download hat die Daten zu diesem Zeitpunkt übernommen.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
