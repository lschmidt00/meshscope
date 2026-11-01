import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { networkId, placement, recommendations } from "../../test/fixtures";
import { createFakeApi, renderWithProviders } from "../../test/utils";

/** Direkte Einträge der Empfehlungsliste (ohne die verschachtelten Handlungsschritte). */
function topLevelItems(): HTMLElement[] {
  const list = screen.getByRole("list", { name: "Empfehlungen" });
  return Array.from(list.querySelectorAll<HTMLElement>(":scope > li"));
}
import { PlacementCards } from "./PlacementCards";
import { RecommendationList } from "./RecommendationList";

describe("RecommendationList", () => {
  it("listet Empfehlungen nach Priorität mit geschätztem Nutzen", () => {
    const api = createFakeApi({});
    renderWithProviders(<RecommendationList networkId={networkId} recommendations={recommendations} />, api.client);
    const items = topLevelItems();
    expect(items).toHaveLength(8);
    expect(items[0]).toHaveTextContent("1. 5-GHz-fähige Geräte ins 5-GHz-Band bringen");
    expect(items[0]).toHaveTextContent("+2,7 Punkte (geschätzt)");
    expect(items[0]).toHaveTextContent("Mittel");
    // Erste Empfehlung ist aufgeklappt, die übrigen zeigen nur den Titel
    expect(within(items[0]!).getByText(/Bandsteuerung/)).toBeInTheDocument();
    expect(within(items[1]!).queryByText(/LAN-Brücke/)).not.toBeInTheDocument();
  });

  it("klappt Details auf und speichert Statusänderungen", async () => {
    const user = userEvent.setup();
    const target = recommendations[1]!;
    const api = createFakeApi({
      [`PATCH /networks/${networkId}/recommendations/${target.id}`]: { ...target, status: "done" },
    });
    renderWithProviders(<RecommendationList networkId={networkId} recommendations={recommendations} />, api.client);
    const item = topLevelItems()[1]!;
    await user.click(within(item).getByRole("button", { name: "Details und Schritte anzeigen" }));
    expect(within(item).getByText(/LAN-Brücke/)).toBeInTheDocument();
    await user.click(within(item).getByRole("button", { name: "✓ Erledigt" }));
    await waitFor(() => expect(api.requests.some((r) => r.method === "PATCH")).toBe(true));
    expect(api.requests.find((r) => r.method === "PATCH")!.body).toEqual({ status: "done" });
  });

  it("zeigt Fehler beim Speichern", async () => {
    const user = userEvent.setup();
    const target = recommendations[0]!;
    const api = createFakeApi({
      [`PATCH /networks/${networkId}/recommendations/${target.id}`]: {
        status: 422,
        body: { status: 422, detail: "Ungültiger Status" },
      },
    });
    renderWithProviders(<RecommendationList networkId={networkId} recommendations={[target]} />, api.client);
    await user.click(screen.getByRole("button", { name: "Verwerfen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ungültiger Status");
  });

  it("meldet ein gut eingerichtetes Mesh", () => {
    renderWithProviders(<RecommendationList networkId={networkId} recommendations={[]} />, createFakeApi({}).client);
    expect(screen.getByText(/Keine offenen Empfehlungen/)).toBeInTheDocument();
  });
});

describe("PlacementCards", () => {
  it("zeigt je Repeater Urteil und Bänder", () => {
    render(<PlacementCards advice={placement} />);
    const cards = within(screen.getByRole("list", { name: "Standortberatung" })).getAllByRole("listitem");
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveTextContent("FRITZ!Repeater 2400");
    expect(cards[0]).toHaveTextContent("Näher heranstellen");
    expect(cards[0]).toHaveTextContent("-79 dBm");
    expect(cards[0]).toHaveTextContent("zu weit");
    expect(cards[1]).toHaveTextContent("Standort beibehalten");
  });

  it("ohne Repeater", () => {
    render(<PlacementCards advice={[]} />);
    expect(screen.getByText("Keine Repeater im Mesh.")).toBeInTheDocument();
  });
});
