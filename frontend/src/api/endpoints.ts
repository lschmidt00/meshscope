/** Typisierte Endpunkte der lokalen API. */
import type { ApiClient } from "./client";
import type {
  Device,
  DiscoveryResult,
  HealthScore,
  HealthScorePage,
  Job,
  MeshNetwork,
  MetricCatalog,
  MonitoringStatus,
  NetworkDetail,
  PlacementAdvice,
  Recommendation,
  RecommendationRun,
  RecommendationStatus,
  RegisterNetworkRequest,
  Report,
  ReportCreate,
  Series,
  Topology,
} from "./types";

export function createEndpoints(client: ApiClient) {
  return {
    startScan: (portProbe: "auto" | "always" | "never" = "auto") =>
      client.request<Job>("/discovery/scans", { method: "POST", body: { port_probe: portProbe } }),
    getJob: (jobId: string) => client.request<Job>(`/jobs/${encodeURIComponent(jobId)}`),
    getCandidates: () => client.request<DiscoveryResult>("/discovery/candidates"),

    listNetworks: () => client.request<MeshNetwork[]>("/networks"),
    registerNetwork: (body: RegisterNetworkRequest) =>
      client.request<NetworkDetail>("/networks", { method: "POST", body }),
    deleteNetwork: (networkId: number) =>
      client.request<void>(`/networks/${networkId}`, { method: "DELETE" }),
    listDevices: (networkId: number) => client.request<Device[]>(`/networks/${networkId}/devices`),

    getTopology: (networkId: number) =>
      client.request<Topology>(`/networks/${networkId}/topology`),
    getLatestHealth: (networkId: number) =>
      client.request<HealthScore>(`/networks/${networkId}/health-scores/latest`),
    listHealth: (networkId: number, limit = 100) =>
      client.request<HealthScorePage>(`/networks/${networkId}/health-scores`, {
        query: { limit },
      }),

    analyze: (networkId: number) =>
      client.request<RecommendationRun>(`/networks/${networkId}/recommendations/refresh`, {
        method: "POST",
        query: { refresh_topology: true },
      }),
    listRecommendations: (networkId: number) =>
      client.request<Recommendation[]>(`/networks/${networkId}/recommendations`),
    setRecommendationStatus: (
      networkId: number,
      recommendationId: number,
      status: RecommendationStatus,
    ) =>
      client.request<Recommendation>(`/networks/${networkId}/recommendations/${recommendationId}`, {
        method: "PATCH",
        body: { status },
      }),
    getPlacement: (networkId: number) =>
      client.request<PlacementAdvice[]>(`/networks/${networkId}/placement`),

    getMeasurementCatalog: (networkId: number) =>
      client.request<MetricCatalog[]>(`/networks/${networkId}/measurements/catalog`),
    getSeries: (networkId: number, metric: string, from: string, to: string, subjectKey?: string) =>
      client.request<Series[]>(`/networks/${networkId}/measurements`, {
        query: { metric, from, to, subject_key: subjectKey },
      }),
    getMonitoringStatus: () => client.request<MonitoringStatus>("/monitoring/status"),

    listReports: (networkId: number) => client.request<Report[]>(`/networks/${networkId}/reports`),
    createReport: (networkId: number, body: ReportCreate) =>
      client.request<Report>(`/networks/${networkId}/reports`, { method: "POST", body }),
    deleteReport: (networkId: number, reportId: number) =>
      client.request<void>(`/networks/${networkId}/reports/${reportId}`, { method: "DELETE" }),
    downloadReport: (report: Report) =>
      client.download(
        `/networks/${report.network_id}/reports/${report.id}/file`,
        report.download_name,
      ),
  };
}

export type Endpoints = ReturnType<typeof createEndpoints>;
