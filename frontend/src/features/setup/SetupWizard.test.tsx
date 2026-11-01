import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { networks } from "../../test/fixtures";
import { createFakeApi, renderWithProviders } from "../../test/utils";
import { SetupWizard } from "./SetupWizard";

const discovered = {
  ip_address: "192.168.178.1",
  mac: "60:B5:8D:00:00:01",
  model: "FRITZ!Box 6690 Cable",
  friendly_name: "FRITZ!Box 6690 Cable",
  manufacturer: "AVM",
  firmware_version: "8.25",
  hardware_version: null,
  serial_number: null,
  device_type: "router",
  mesh_role: "unknown",
  tr064_available: true,
  sources: ["ssdp", "description"],
};

function job(state: string, extra: object = {}) {
  return {
    id: "job-1",
    kind: "discovery",
    state,
    progress: state === "succeeded" ? 1 : 0.5,
    message: "Suche …",
    created_at: "2026-11-01T12:00:00Z",
    started_at: null,
    finished_at: null,
    error: null,
    result: null,
    ...extra,
  };
}

describe("SetupWizard", () => {
  it("sucht Geräte, übernimmt die IP und richtet das Netzwerk ein", async () => {
    const user = userEvent.setup();
    const onDone = vi.fn();
    let polls = 0;
    const api = createFakeApi({
      "POST /discovery/scans": { status: 202, body: job("running") },
      "GET /jobs/job-1": () =>
        ++polls < 2
          ? job("running")
          : job("succeeded", {
              result: { scanned_at: null, duration_s: 1, devices: [discovered], interfaces: [], warnings: ["Test-Hinweis"] },
            }),
      "POST /networks": { status: 201, body: { network: networks[0], devices: [] } },
    });
    renderWithProviders(<SetupWizard onDone={onDone} />, api.client);

    await user.click(screen.getByRole("button", { name: "Netzwerk durchsuchen" }));
    const option = await screen.findByRole("button", { name: /FRITZ!Box 6690 Cable/ }, { timeout: 3000 });
    expect(screen.getByText("Hinweis: Test-Hinweis")).toBeInTheDocument();
    await user.click(option);
    expect(option).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("IP-Adresse")).toHaveValue("192.168.178.1");

    await user.type(screen.getByLabelText(/FRITZ!Box-Benutzer/), "fmo");
    await user.type(screen.getByLabelText("Passwort"), "geheim");
    await user.click(screen.getByRole("button", { name: "Verbinden und einrichten" }));

    await waitFor(() => expect(onDone).toHaveBeenCalledWith(networks[0]!.id));
    const register = api.requests.find((r) => r.method === "POST" && r.path === "/networks")!;
    expect(register.body).toEqual({
      ip_address: "192.168.178.1",
      username: "fmo",
      password: "geheim",
      name: "Heimnetz",
    });
  });

  it("zeigt Anmeldefehler der FRITZ!Box verständlich an", async () => {
    const user = userEvent.setup();
    const api = createFakeApi({
      "POST /networks": {
        status: 502,
        body: { status: 502, code: "device_authentication_failed", detail: "Die Anmeldung am Gerät ist fehlgeschlagen." },
      },
    });
    renderWithProviders(<SetupWizard onDone={vi.fn()} onCancel={vi.fn()} />, api.client);
    await user.type(screen.getByLabelText("IP-Adresse"), "192.168.178.1");
    await user.type(screen.getByLabelText("Passwort"), "falsch");
    await user.click(screen.getByRole("button", { name: "Verbinden und einrichten" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Die Anmeldung am Gerät ist fehlgeschlagen.");
    expect(screen.getByRole("button", { name: "Abbrechen" })).toBeInTheDocument();
  });

  it("meldet fehlgeschlagene Suche und leere Ergebnisse", async () => {
    const user = userEvent.setup();
    const api = createFakeApi({
      "POST /discovery/scans": { status: 202, body: job("running") },
      "GET /jobs/job-1": job("succeeded", {
        result: { scanned_at: null, duration_s: 1, devices: [], interfaces: [], warnings: [] },
      }),
    });
    renderWithProviders(<SetupWizard onDone={vi.fn()} />, api.client);
    await user.click(screen.getByRole("button", { name: "Netzwerk durchsuchen" }));
    expect(await screen.findByText(/Keine FRITZ!-Geräte gefunden/)).toBeInTheDocument();
  });
});
