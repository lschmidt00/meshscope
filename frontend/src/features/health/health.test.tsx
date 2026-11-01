import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { health, healthHistory } from "../../test/fixtures";
import { CategoryBars } from "./CategoryBars";
import { HealthTrend, toTrendPoints } from "./HealthTrend";
import { ScoreSummary } from "./ScoreSummary";

describe("ScoreSummary", () => {
  it("zeigt Gesamtwert, Note und Abdeckung", () => {
    render(<ScoreSummary score={health} />);
    expect(screen.getByTestId("health-total")).toHaveTextContent("85");
    expect(screen.getByText("Note B")).toBeInTheDocument();
    expect(screen.getByText("gut")).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`Datenabdeckung ${Math.round(health.coverage * 100)} %`))).toBeInTheDocument();
  });
});

describe("CategoryBars", () => {
  it("beschriftet jede Kategorie mit ihrem Wert und erklärt sie im Tooltip", () => {
    render(<CategoryBars components={health.components} />);
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(6);
    expect(items[0]).toHaveTextContent("Signalqualität");
    expect(items[0]).toHaveTextContent("83");
    expect(items[5]).toHaveTextContent("Roaming");
    expect(screen.getAllByRole("tooltip", { hidden: true })[1]).toHaveTextContent("Gewicht 20 %");
  });

  it("zeigt fehlende Daten als Strich", () => {
    render(<CategoryBars components={[{ ...health.components[0]!, score: null }]} />);
    expect(screen.getByText("–")).toBeInTheDocument();
    expect(screen.getByRole("tooltip", { hidden: true })).toHaveTextContent("keine Daten");
  });
});

describe("HealthTrend", () => {
  it("braucht mindestens zwei Analysen", () => {
    render(<HealthTrend items={healthHistory.items.slice(0, 1)} />);
    expect(screen.getByText(/ab der zweiten Analyse/)).toBeInTheDocument();
  });

  it("sortiert Punkte zeitlich und rendert das Diagramm", () => {
    const second = { ...healthHistory.items[0]!, id: 99, total: 90, computed_at: "2026-10-31T13:00:00Z" };
    const points = toTrendPoints([second, healthHistory.items[0]!]);
    expect(points[0]!.time).toBeLessThan(points[1]!.time);
    render(<HealthTrend items={[second, healthHistory.items[0]!]} />);
    expect(screen.getByRole("img", { name: /über 2 Analysen/ })).toBeInTheDocument();
  });
});
