/** Übersicht eines Netzwerks: Score, Teilbewertungen, Verlauf, Mesh-Graph, Empfehlungen. */
import { lazy, Suspense } from "react";

import {
  useAnalyze,
  useDevices,
  useHealthHistory,
  useLatestHealth,
  usePlacement,
  useRecommendations,
  useTopology,
} from "../../api/hooks";
import type { MeshNetwork } from "../../api/types";
import { Button, Card, ErrorBox, Spinner } from "../../shared/components/ui";
import { DeviceTable } from "../devices/DeviceTable";
import { CategoryBars } from "../health/CategoryBars";
import { ScoreSummary } from "../health/ScoreSummary";
import { PlacementCards } from "../recommendations/PlacementCards";
import { RecommendationList } from "../recommendations/RecommendationList";
import { ReportsCard } from "../reports/ReportsCard";
import { MonitoringBadge } from "./MonitoringBadge";

// Diagramm- und Graphbibliotheken erst bei Bedarf laden (kleinerer Start-Bundle).
const HealthTrend = lazy(() =>
  import("../health/HealthTrend").then((module) => ({ default: module.HealthTrend })),
);
const HistoryChart = lazy(() =>
  import("../history/HistoryChart").then((module) => ({ default: module.HistoryChart })),
);
const TopologyGraph = lazy(() =>
  import("../topology/TopologyGraph").then((module) => ({ default: module.TopologyGraph })),
);

export function Dashboard({ network }: { network: MeshNetwork }) {
  const id = network.id;
  const analyze = useAnalyze(id);
  const health = useLatestHealth(id);
  // Weitere Daten erst laden, wenn eine Analyse vorliegt (vermeidet erwartbare 404-Antworten).
  const analyzed = Boolean(health.data);
  const history = useHealthHistory(id, analyzed);
  const topology = useTopology(id, analyzed);
  const recommendations = useRecommendations(id, analyzed);
  const placement = usePlacement(id, analyzed);
  const devices = useDevices(id, analyzed);

  const analyzeButton = (
    <Button variant="primary" onClick={() => analyze.mutate()} disabled={analyze.isPending}>
      {analyze.isPending ? "Analysiere …" : "Jetzt analysieren"}
    </Button>
  );

  if (health.isPending) return <Spinner />;
  if (health.isError) return <ErrorBox error={health.error} />;

  if (health.data === null) {
    return (
      <Card className="mx-auto max-w-xl text-center">
        <h2 className="text-lg font-semibold">Noch keine Analyse vorhanden</h2>
        <p className="mt-2 text-sm text-[var(--text-secondary)]">
          Die Analyse liest das Mesh über die FRITZ!Box aus, bewertet es und erstellt
          Empfehlungen. Das dauert einige Sekunden.
        </p>
        <div className="mt-4 flex justify-center">{analyzeButton}</div>
        {analyze.isError && (
          <div className="mt-4 text-left">
            <ErrorBox error={analyze.error} title="Analyse fehlgeschlagen" />
          </div>
        )}
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{network.name}</h1>
          <p className="text-sm text-[var(--text-secondary)]">Mesh Master {network.master_mac}</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <MonitoringBadge networkId={id} />
          {analyzeButton}
        </div>
      </div>
      {analyze.isError && <ErrorBox error={analyze.error} title="Analyse fehlgeschlagen" />}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)_minmax(0,1fr)]">
        <Card>
          <ScoreSummary score={health.data} />
        </Card>
        <Card title="Teilbewertungen">
          <CategoryBars components={health.data.components} />
        </Card>
        <Card title="Verlauf">
          {history.data ? (
            <Suspense fallback={<Spinner />}>
              <HealthTrend items={history.data.items} />
            </Suspense>
          ) : (
            <Spinner />
          )}
        </Card>
      </div>

      <Card title="Empfehlungen">
        {recommendations.isError && <ErrorBox error={recommendations.error} />}
        {recommendations.data ? (
          <RecommendationList networkId={id} recommendations={recommendations.data} />
        ) : (
          <Spinner />
        )}
      </Card>

      <Card title="Mesh-Topologie">
        {topology.isError && <ErrorBox error={topology.error} />}
        {topology.data && (
          <Suspense fallback={<Spinner label="Lade Graph …" />}>
            <TopologyGraph topology={topology.data} />
          </Suspense>
        )}
        {topology.data === null && (
          <p className="text-sm text-[var(--text-secondary)]">Noch keine Topologie erfasst.</p>
        )}
      </Card>

      <Card title="Messwerte im Verlauf">
        <Suspense fallback={<Spinner />}>
          <HistoryChart networkId={id} />
        </Suspense>
      </Card>

      <Card title="Standortberatung">
        {placement.data ? <PlacementCards advice={placement.data} /> : placement.isPending && <Spinner />}
      </Card>

      <Card title="AVM-Geräte">
        {devices.data ? <DeviceTable devices={devices.data} /> : <Spinner />}
      </Card>

      <Card title="PDF-Berichte">
        <ReportsCard networkId={id} />
      </Card>
    </div>
  );
}
