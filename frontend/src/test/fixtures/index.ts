/** Fixtures, erzeugt aus dem echten Backend (anonymisiertes reales Netz, siehe docs/07-frontend.md). */
import type {
  Device,
  HealthScore,
  HealthScorePage,
  MeshNetwork,
  MetricCatalog,
  MonitoringStatus,
  PlacementAdvice,
  Recommendation,
  Series,
  Topology,
} from "../../api/types";
import catalogJson from "./catalog.json";
import devicesJson from "./devices.json";
import healthJson from "./health.json";
import healthHistoryJson from "./healthHistory.json";
import monitoringStatusJson from "./monitoringStatus.json";
import networksJson from "./networks.json";
import placementJson from "./placement.json";
import recommendationsJson from "./recommendations.json";
import seriesHealthJson from "./seriesHealth.json";
import seriesLinkSignalJson from "./seriesLinkSignal.json";
import topologyJson from "./topology.json";

export const networks = networksJson as unknown as MeshNetwork[];
export const devices = devicesJson as unknown as Device[];
export const topology = topologyJson as unknown as Topology;
export const health = healthJson as unknown as HealthScore;
export const healthHistory = healthHistoryJson as unknown as HealthScorePage;
export const recommendations = recommendationsJson as unknown as Recommendation[];
export const placement = placementJson as unknown as PlacementAdvice[];
export const catalog = catalogJson as unknown as MetricCatalog[];
export const seriesLinkSignal = seriesLinkSignalJson as unknown as Series[];
export const seriesHealth = seriesHealthJson as unknown as Series[];
export const monitoringStatus = monitoringStatusJson as unknown as MonitoringStatus;
export const networkId = networks[0]!.id;
