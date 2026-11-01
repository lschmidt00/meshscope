import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { filenameFrom } from "../../api/client";
import type { Report } from "../../api/types";
import { createFakeApi, renderWithProviders } from "../../test/utils";
import { formatSize, ReportsCard } from "./ReportsCard";
import { saveFile } from "./saveFile";

function report(overrides: Partial<Report> = {}): Report {
  return {
    id: 7,
    network_id: 1,
    health_score_id: 3,
    title: "Netzwerkbericht Heimnetz",
    created_at: "2026-11-01T11:00:00Z",
    period_start: "2026-10-02T11:00:00Z",
    period_end: "2026-11-01T11:00:00Z",
    anonymized: false,
    size_bytes: 54_321,
    file_sha256: "a".repeat(64),
    download_name: "Mesh-Bericht_2026-11-01_1200.pdf",
    ...overrides,
  };
}

/** jsdom kennt keine Blob-URLs: nur die statischen Methoden ersetzen (nicht den Konstruktor). */
function stubBlobUrls(create: () => string, revoke: (url: string) => void): () => void {
  const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
  URL.createObjectURL = create;
  URL.revokeObjectURL = revoke;
  return () => {
    URL.createObjectURL = original.create;
    URL.revokeObjectURL = original.revoke;
  };
}

function pdfResponse(name: string): Response {
  return new Response("%PDF-1.4", {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}`,
    },
  });
}

describe("filenameFrom", () => {
  it("liest filename* und filename", () => {
    expect(filenameFrom("attachment; filename*=UTF-8''Bericht%20%C3%BC.pdf")).toBe("Bericht ü.pdf");
    expect(filenameFrom('attachment; filename="a b.pdf"')).toBe("a b.pdf");
    expect(filenameFrom("attachment; filename*=UTF-8''%E0%A4%A")).toBeNull();
    expect(filenameFrom("attachment")).toBeNull();
    expect(filenameFrom(null)).toBeNull();
  });
});

describe("formatSize", () => {
  it("formatiert Bytes, KB und MB", () => {
    expect(formatSize(512)).toBe("512 B");
    expect(formatSize(54_321)).toBe("53 KB");
    expect(formatSize(2.5 * 1024 * 1024)).toBe("2,5 MB");
  });
});

describe("saveFile", () => {
  it("löst einen Download mit Dateinamen aus und gibt die URL wieder frei", () => {
    vi.useFakeTimers();
    const create = vi.fn(() => "blob:test");
    const revoke = vi.fn();
    const restore = stubBlobUrls(create, revoke);
    const clicks: string[] = [];
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        clicks.push(this.download);
      });
    saveFile({ blob: new Blob(["x"]), filename: "bericht.pdf" });
    expect(clicks).toEqual(["bericht.pdf"]);
    expect(document.querySelector("a")).toBeNull();
    vi.runAllTimers();
    expect(revoke).toHaveBeenCalledWith("blob:test");
    click.mockRestore();
    restore();
    vi.useRealTimers();
  });
});

describe("ReportsCard", () => {
  const saved: string[] = [];
  let restoreUrls: () => void = () => undefined;

  beforeEach(() => {
    saved.length = 0;
    restoreUrls = stubBlobUrls(
      () => "blob:test",
      () => undefined,
    );
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this.download);
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    restoreUrls();
  });

  it("zeigt den leeren Zustand", async () => {
    const api = createFakeApi({ "GET /networks/1/reports": [] });
    renderWithProviders(<ReportsCard networkId={1} />, api.client);
    expect(await screen.findByText("Noch keine Berichte erstellt.")).toBeInTheDocument();
  });

  it("erstellt einen anonymisierten Bericht und lädt ihn sofort herunter", async () => {
    const created = report({ id: 8, anonymized: true, download_name: "Mesh-Bericht_anonym.pdf" });
    let list: Report[] = [];
    const api = createFakeApi({
      "GET /networks/1/reports": () => list,
      "POST /networks/1/reports": () => {
        list = [created];
        return { status: 201, body: created };
      },
      "GET /networks/1/reports/8/file": () => pdfResponse("Mesh-Bericht_anonym.pdf"),
    });
    renderWithProviders(<ReportsCard networkId={1} />, api.client);
    await screen.findByText("Noch keine Berichte erstellt.");

    fireEvent.change(screen.getByLabelText("Zeitraum"), { target: { value: "90" } });
    fireEvent.click(screen.getByLabelText("Anonymisieren (zum Weitergeben)"));
    fireEvent.click(screen.getByRole("button", { name: "PDF-Bericht erstellen" }));

    await waitFor(() => expect(saved).toEqual(["Mesh-Bericht_anonym.pdf"]));
    const post = api.requests.find((r) => r.method === "POST");
    expect(post?.body).toEqual({ period_days: 90, anonymize: true });
    const download = api.requests.find((r) => r.path.endsWith("/file"));
    expect(download?.headers.Authorization).toBe("Bearer test-token");
    expect(await screen.findByText(/30 Tage · 53 KB · anonymisiert/)).toBeInTheDocument();
  });

  it("lädt vorhandene Berichte herunter und löscht sie", async () => {
    let list = [report()];
    const api = createFakeApi({
      "GET /networks/1/reports": () => list,
      "GET /networks/1/reports/7/file": () => pdfResponse("Mesh-Bericht_2026-11-01_1200.pdf"),
      "DELETE /networks/1/reports/7": () => {
        list = [];
        return { status: 204 };
      },
    });
    renderWithProviders(<ReportsCard networkId={1} />, api.client);
    fireEvent.click(await screen.findByRole("button", { name: /herunterladen$/ }));
    await waitFor(() => expect(saved).toEqual(["Mesh-Bericht_2026-11-01_1200.pdf"]));

    fireEvent.click(screen.getByRole("button", { name: /löschen$/ }));
    expect(await screen.findByText("Noch keine Berichte erstellt.")).toBeInTheDocument();
  });

  it("zeigt Fehler beim Erstellen und Herunterladen", async () => {
    const api = createFakeApi({
      "GET /networks/1/reports": [report({ period_end: "2026-10-03T11:00:00Z" })],
      "POST /networks/1/reports": {
        status: 404,
        body: { status: 404, code: "not_found", detail: "Es liegt keine Topologie vor." },
      },
      "GET /networks/1/reports/7/file": {
        status: 404,
        body: { status: 404, code: "not_found", detail: "Die Berichtsdatei existiert nicht mehr." },
      },
    });
    renderWithProviders(<ReportsCard networkId={1} />, api.client);
    expect(await screen.findByText(/1 Tag · 53 KB/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "PDF-Bericht erstellen" }));
    expect(await screen.findByText("Es liegt keine Topologie vor.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /herunterladen$/ }));
    expect(await screen.findByText("Die Berichtsdatei existiert nicht mehr.")).toBeInTheDocument();
    expect(saved).toEqual([]);
  });
});
