/** Fixtures, erzeugt aus dem echten Backend (anonymisiertes reales Netz, siehe docs/07-frontend.md). */
import type {
  Device,
  HealthScore,
  HealthScorePage,
  MeshNetwork,
  PlacementAdvice,
  Recommendation,
  Topology,
} from "../../api/types";
import devicesJson from "./devices.json";
import healthJson from "./health.json";
import healthHistoryJson from "./healthHistory.json";
import networksJson from "./networks.json";
import placementJson from "./placement.json";
import recommendationsJson from "./recommendations.json";
import topologyJson from "./topology.json";

export const networks = networksJson as unknown as MeshNetwork[];
export const devices = devicesJson as unknown as Device[];
export const topology = topologyJson as unknown as Topology;
export const health = healthJson as unknown as HealthScore;
export const healthHistory = healthHistoryJson as unknown as HealthScorePage;
export const recommendations = recommendationsJson as unknown as Recommendation[];
export const placement = placementJson as unknown as PlacementAdvice[];
export const networkId = networks[0]!.id;
