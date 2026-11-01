import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import {
  catalog,
  devices,
  health,
  healthHistory,
  monitoringStatus,
  networkId,
  networks,
  placement,
  recommendations,
  seriesHealth,
  topology,
} from "./test/fixtures";
import { createFakeApi, renderWithProviders } from "./test/utils";

const base = `/networks/${networkId}`;

function dashboardRoutes(overrides: Record<string, unknown> = {}) {
  return {
    "GET /networks": networks,
    [`GET ${base}/health-scores/latest`]: health,
    [`GET ${base}/health-scores`]: healthHistory,
    [`GET ${base}/topology`]: topology,
    [`GET ${base}/recommendations`]: recommendations,
    [`GET ${base}/placement`]: placement,
    [`GET ${base}/devices`]: devices,
    [`GET ${base}/measurements/catalog`]: catalog,
    [`GET ${base}/measurements`]: seriesHealth,
    "GET /monitoring/status": monitoringStatus,
    ...overrides,
  };
}

describe("App", () => {
  it("startet ohne Netzwerk mit der Einrichtung", async () => {
    renderWithProviders(<App />, createFakeApi({ "GET /networks": [] }).client);
    expect(await screen.findByRole("heading", { name: "FRITZ!-Mesh einrichten" })).toBeInTheDocument();
  });

  it("zeigt Verbindungsfehler mit Wiederholen", async () => {
    const api = createFakeApi({ "GET /networks": { status: 401, body: { status: 401, detail: "Ungültiger API-Token." } } });
    renderWithProviders(<App />, api.client);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ungültiger API-Token.");
    expect(screen.getByRole("button", { name: "Erneut versuchen" })).toBeInTheDocument();
  });

  it("zeigt das Dashboard des realen Netzes", async () => {
    renderWithProviders(<App />, createFakeApi(dashboardRoutes()).client);
    expect(await screen.findByRole("heading", { name: "Heimnetz" })).toBeInTheDocument();
    expect(screen.getByTestId("health-total")).toHaveTextContent("85");
    expect(await screen.findByRole("list", { name: "Empfehlungen" })).toBeInTheDocument();
    expect(await screen.findByRole("list", { name: "Standortberatung" })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "AVM-Geräte" });
    expect(within(table).getAllByRole("row").length).toBeGreaterThan(1);
    expect(await screen.findByTestId("topology-canvas", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByLabelText("Legende")).toHaveTextContent("Mesh Repeater");
    expect(await screen.findByRole("combobox", { name: "Messwert" })).toBeInTheDocument();
  });

  it("bietet ohne Analyse den Start der ersten Analyse an", async () => {
    const user = userEvent.setup();
    const api = createFakeApi(
      dashboardRoutes({
        [`GET ${base}/health-scores/latest`]: { status: 404, body: { status: 404 } },
        [`POST ${base}/recommendations/refresh`]: { health: healthHistory.items[0], recommendations: [] },
      }),
    );
    renderWithProviders(<App />, api.client);
    await user.click(await screen.findByRole("button", { name: "Jetzt analysieren" }));
    await waitFor(() =>
      expect(api.requests.some((r) => r.method === "POST" && r.query.get("refresh_topology") === "true")).toBe(true),
    );
  });

  it("öffnet die Einrichtung für ein weiteres Netzwerk", async () => {
    const user = userEvent.setup();
    renderWithProviders(<App />, createFakeApi(dashboardRoutes()).client);
    await user.click(await screen.findByRole("button", { name: "+ Netzwerk hinzufügen" }));
    expect(screen.getByRole("heading", { name: "FRITZ!-Mesh einrichten" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByRole("heading", { name: "Heimnetz" })).toBeInTheDocument();
  });
});
