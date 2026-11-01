/** Kurznamen für die aus dem OpenAPI-Schema generierten Typen (src/api/schema.d.ts). */
import type { components } from "./schema";

type Schemas = components["schemas"];

export type MeshNetwork = Schemas["MeshNetworkRead"];
export type Device = Schemas["DeviceRead"];
export type NetworkDetail = Schemas["NetworkDetailRead"];
export type DiscoveredDevice = Schemas["DiscoveredDeviceRead"];
export type DiscoveryResult = Schemas["DiscoveryResultRead"];
export type Job = Schemas["JobRead"];
export type Topology = Schemas["TopologyRead"];
export type TopologyNode = Schemas["TopologyNodeRead"];
export type TopologyLink = Schemas["TopologyLinkRead"];
export type HealthScore = Schemas["HealthScoreRead"];
export type HealthScoreSummary = Schemas["HealthScoreSummaryRead"];
export type HealthScorePage = Schemas["HealthScorePageRead"];
export type ScoreComponent = Schemas["ScoreComponentRead"];
export type Finding = Schemas["FindingRead"];
export type Recommendation = Schemas["RecommendationRead"];
export type RecommendationRun = Schemas["RecommendationRunRead"];
export type PlacementAdvice = Schemas["PlacementAdviceRead"];
export type RegisterNetworkRequest = Schemas["RegisterNetworkRequest"];
export type Report = Schemas["ReportRead"];
export type ReportCreate = Schemas["ReportCreate"];

export type NodeKind = Schemas["NodeKind"];
export type WifiBand = Schemas["WifiBand"];
export type Medium = Schemas["Medium"];
export type Priority = Schemas["Priority"];
export type RecommendationStatus = Schemas["RecommendationStatus"];
export type HealthCategory = Schemas["HealthCategory"];
export type PlacementVerdict = Schemas["PlacementVerdict"];
export type Grade = Schemas["Grade"];
export type Series = Schemas["SeriesRead"];
export type MetricCatalog = Schemas["MetricCatalogRead"];
export type MonitoringStatus = Schemas["MonitoringStatusRead"];
