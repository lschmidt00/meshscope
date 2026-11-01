import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { MetricCatalog } from "../../api/types";
import { catalog, monitoringStatus, networkId, seriesHealth, seriesLinkSignal } from "../../test/fixtures";
import { createFakeApi, type RecordedRequest, renderWithProviders } from "../../test/utils";
import { MonitoringBadge } from "../dashboard/MonitoringBadge";
import { colorSlots, formatValue, mergeSeries, seriesColor, summarize } from "./chartData";
import { HistoryChart } from "./HistoryChart";

const base = `/networks/${networkId}`;

describe("chartData", () => {
  it("führt Serien je Zeitpunkt zusammen", () => {
    const rows = mergeSeries(seriesLinkSignal);
    expect(rows).toHaveLength(3);
    expect(rows[0]!.time).toBeLessThan(rows[1]!.time);
    expect(Object.keys(rows[0]!)).toHaveLength(7); // time + 6 Verbindungen
  });

  it("vergibt Farben stabil nach Katalogposition", () => {
    const link = catalog.find((c) => c.metric === "link.signal_dbm")!;
    const slots = colorSlots(link);
    expect(slots.get(link.subjects[0]!.subject_key)).toBe(0);
    expect(slots.get(link.subjects[5]!.subject_key)).toBe(5);
    expect(colorSlots(undefined).size).toBe(0);
    expect(seriesColor(2)).toBe("var(--series-3)");
  });

  it("formatiert Werte mit Einheit", () => {
    expect(formatValue(-79, "dBm")).toBe("-79 dBm");
    expect(formatValue(1201.4, "Mbit/s")).toBe("1.201 Mbit/s");
    expect(formatValue(49.03, "Punkte")).toBe("49 Punkte");
    expect(formatValue(5, "")).toBe("5");
  });

  it("fasst Serien für die Tabelle zusammen", () => {
    const [first] = summarize(seriesHealth);
    expect(first).toMatchObject({ label: "Netzwerk", latest: 85, min: 85, max: 85, count: 3 });
    expect(summarize([{ ...seriesHealth[0]!, points: [] }])[0]).toMatchObject({ latest: null, count: 0 });
  });
});

describe("HistoryChart", () => {
  it("zeigt den ersten Messwert und wechselt Metrik und Zeitraum", async () => {
    const user = userEvent.setup();
    const api = createFakeApi({
      [`GET ${base}/measurements/catalog`]: catalog,
      [`GET ${base}/measurements`]: (request: RecordedRequest) =>
        request.query.get("metric") === "link.signal_dbm" ? seriesLinkSignal : seriesHealth,
    });
    renderWithProviders(<HistoryChart networkId={networkId} />, api.client);

    const metric = await screen.findByRole("combobox", { name: "Messwert" });
    expect(metric).toHaveValue("network.health_score");
    expect(await screen.findByRole("img", { name: /Health-Score – 1 Serie\(n\), 3 Zeitpunkte/ })).toBeInTheDocument();

    await user.selectOptions(metric, "link.signal_dbm");
    expect(await screen.findByRole("img", { name: /6 Serie\(n\)/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "7 Tage" }));
    await waitFor(() => {
      const last = api.requests.filter((r) => r.path === `${base}/measurements`).at(-1)!;
      const hours = (Date.parse(last.query.get("to")!) - Date.parse(last.query.get("from")!)) / 3_600_000;
      expect(Math.round(hours)).toBe(168);
    });
    expect(screen.getByRole("button", { name: "7 Tage" })).toHaveAttribute("aria-pressed", "true");
  });

  it("bietet eine Tabellenansicht", async () => {
    const user = userEvent.setup();
    const api = createFakeApi({
      [`GET ${base}/measurements/catalog`]: catalog,
      [`GET ${base}/measurements`]: seriesLinkSignal,
    });
    renderWithProviders(<HistoryChart networkId={networkId} />, api.client);
    await user.selectOptions(await screen.findByRole("combobox", { name: "Messwert" }), "link.signal_dbm");
    await user.click(screen.getByRole("button", { name: "Als Tabelle anzeigen" }));
    const table = await screen.findByRole("table", { name: "Messwerte als Tabelle" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(7);
    expect(table).toHaveTextContent("FRITZ!Repeater 2400 · 5 GHz");
    expect(table).toHaveTextContent("-79 dBm");
  });

  it("wählt bei vielen Serien ein einzelnes Gerät", async () => {
    const many: MetricCatalog = {
      metric: "client.signal_dbm",
      label: "Signal der Geräte",
      unit: "dBm",
      subject_type: "client",
      subjects: Array.from({ length: 10 }, (_, i) => ({ subject_key: `AA:00:00:00:00:0${i}`, label: `Gerät ${i}` })),
    };
    const api = createFakeApi({
      [`GET ${base}/measurements/catalog`]: [many],
      [`GET ${base}/measurements`]: [],
    });
    renderWithProviders(<HistoryChart networkId={networkId} />, api.client);
    expect(await screen.findByRole("combobox", { name: "Gerät" })).toHaveValue("AA:00:00:00:00:00");
    await waitFor(() =>
      expect(api.requests.some((r) => r.query.get("subject_key") === "AA:00:00:00:00:00")).toBe(true),
    );
    expect(await screen.findByText("Keine Messwerte im gewählten Zeitraum.")).toBeInTheDocument();
  });

  it("erklärt fehlende Messwerte", async () => {
    renderWithProviders(
      <HistoryChart networkId={networkId} />,
      createFakeApi({ [`GET ${base}/measurements/catalog`]: [] }).client,
    );
    expect(await screen.findByText(/Noch keine Messwerte/)).toBeInTheDocument();
  });
});

describe("MonitoringBadge", () => {
  it("zeigt Intervall und letzten Lauf", async () => {
    const status = { ...monitoringStatus, enabled: true, next_run_at: "2026-10-31T12:45:00Z" };
    renderWithProviders(
      <MonitoringBadge networkId={networkId} />,
      createFakeApi({ "GET /monitoring/status": status }).client,
    );
    expect(await screen.findByText(/Automatische Messung alle 15 min · zuletzt/)).toBeInTheDocument();
    expect(screen.getByText(/nächste/)).toBeInTheDocument();
  });

  it("meldet Fehler und ausgeschaltete Messung", async () => {
    const failed = {
      ...monitoringStatus,
      enabled: true,
      results: [{ ...monitoringStatus.results[0]!, ok: false, message: "FRITZ!Box nicht erreichbar" }],
    };
    const { unmount } = renderWithProviders(
      <MonitoringBadge networkId={networkId} />,
      createFakeApi({ "GET /monitoring/status": failed }).client,
    );
    expect(await screen.findByText(/Letzte Messung fehlgeschlagen: FRITZ!Box nicht erreichbar/)).toBeInTheDocument();
    unmount();
    renderWithProviders(
      <MonitoringBadge networkId={networkId} />,
      createFakeApi({ "GET /monitoring/status": monitoringStatus }).client,
    );
    expect(await screen.findByText("Automatische Messung aus")).toBeInTheDocument();
  });
});
