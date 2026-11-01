/** TanStack-Query-Hooks: Server-State-Verwaltung (Cache, Neuladen, Invalidierung). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "./client";
import { useApi } from "./context";
import type { RecommendationStatus, RegisterNetworkRequest, ReportCreate } from "./types";

export const queryKeys = {
  networks: ["networks"] as const,
  network: (id: number) => ["network", id] as const,
  devices: (id: number) => ["network", id, "devices"] as const,
  topology: (id: number) => ["network", id, "topology"] as const,
  health: (id: number) => ["network", id, "health"] as const,
  healthHistory: (id: number) => ["network", id, "health-history"] as const,
  recommendations: (id: number) => ["network", id, "recommendations"] as const,
  placement: (id: number) => ["network", id, "placement"] as const,
  catalog: (id: number) => ["network", id, "measurement-catalog"] as const,
  series: (id: number, metric: string, range: string, subject: string | undefined) =>
    ["network", id, "series", metric, range, subject ?? "*"] as const,
  reports: (id: number) => ["network", id, "reports"] as const,
  monitoring: ["monitoring-status"] as const,
  job: (id: string) => ["job", id] as const,
};

/** 404 bedeutet hier „noch keine Daten“ – kein Fehlerzustand. */
async function orNull<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function useNetworks() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.networks, queryFn: api.listNetworks });
}

export function useDevices(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.devices(networkId),
    queryFn: () => api.listDevices(networkId),
    enabled,
  });
}

export function useTopology(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.topology(networkId),
    queryFn: () => orNull(api.getTopology(networkId)),
    enabled,
  });
}

export function useLatestHealth(networkId: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.health(networkId),
    queryFn: () => orNull(api.getLatestHealth(networkId)),
  });
}

export function useHealthHistory(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.healthHistory(networkId),
    queryFn: () => api.listHealth(networkId),
    enabled,
  });
}

export function useRecommendations(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.recommendations(networkId),
    queryFn: () => api.listRecommendations(networkId),
    enabled,
  });
}

export function usePlacement(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.placement(networkId),
    queryFn: () => orNull(api.getPlacement(networkId)),
    enabled,
  });
}

/** Liest Topologie neu, berechnet Health-Score und Empfehlungen (ein Klick „Analysieren“). */
export function useAnalyze(networkId: number) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.analyze(networkId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.network(networkId) }),
  });
}

export function useSetRecommendationStatus(networkId: number) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: RecommendationStatus }) =>
      api.setRecommendationStatus(networkId, id, status),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.recommendations(networkId) }),
  });
}

export function useRegisterNetwork() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: RegisterNetworkRequest) => api.registerNetwork(body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.networks }),
  });
}

const JOB_POLL_MS = 500;

/** Startet einen Netzwerkscan und pollt den Job bis zum Ende. */
export function useDiscoveryScan() {
  const api = useApi();
  const start = useMutation({ mutationFn: () => api.startScan("auto") });
  const jobId = start.data?.id;
  const job = useQuery({
    queryKey: queryKeys.job(jobId ?? "none"),
    queryFn: () => api.getJob(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === "succeeded" || state === "failed" ? false : JOB_POLL_MS;
    },
  });
  return { start, job };
}

export function useMeasurementCatalog(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.catalog(networkId),
    queryFn: () => api.getMeasurementCatalog(networkId),
    enabled,
  });
}

export const RANGE_HOURS = { "24h": 24, "7d": 24 * 7, "30d": 24 * 30 } as const;
export type RangeKey = keyof typeof RANGE_HOURS;

export function useSeries(
  networkId: number,
  metric: string | null,
  range: RangeKey,
  subjectKey?: string,
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.series(networkId, metric ?? "", range, subjectKey),
    queryFn: () => {
      const to = new Date();
      const from = new Date(to.getTime() - RANGE_HOURS[range] * 3_600_000);
      return api.getSeries(networkId, metric as string, from.toISOString(), to.toISOString(), subjectKey);
    },
    enabled: Boolean(metric),
  });
}

const MONITORING_POLL_MS = 30_000;

export function useMonitoringStatus() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.monitoring,
    queryFn: api.getMonitoringStatus,
    refetchInterval: MONITORING_POLL_MS,
  });
}

export function useReports(networkId: number, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.reports(networkId),
    queryFn: () => api.listReports(networkId),
    enabled,
  });
}

export function useCreateReport(networkId: number) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: ReportCreate) => api.createReport(networkId, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.reports(networkId) }),
  });
}

export function useDeleteReport(networkId: number) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reportId: number) => api.deleteReport(networkId, reportId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.reports(networkId) }),
  });
}
