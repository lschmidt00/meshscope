/** Schlanker, typisierter HTTP-Client für die lokale API (RFC-9457-Fehler). */
import { type BackendConnection, resolveConnection } from "./connection";

export const API_PREFIX = "/api/v1";

export interface ProblemDetails {
  type?: string;
  title?: string;
  status: number;
  detail?: string;
  code?: string;
  request_id?: string | null;
  errors?: { loc: (string | number)[]; msg: string; type: string }[];
}

export class ApiError extends Error {
  override name = "ApiError";

  constructor(
    readonly status: number,
    readonly problem: ProblemDetails,
  ) {
    super(problem.detail ?? problem.title ?? `HTTP ${status}`);
  }

  get code(): string | undefined {
    return this.problem.code;
  }
}

type Query = Record<string, string | number | boolean | (string | number)[] | undefined>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Query;
  signal?: AbortSignal;
}

function buildUrl(baseUrl: string, path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === undefined) continue;
    for (const item of Array.isArray(value) ? value : [value]) params.append(key, String(item));
  }
  const suffix = params.size > 0 ? `?${params.toString()}` : "";
  return `${baseUrl}${API_PREFIX}${path}${suffix}`;
}

async function toError(response: Response): Promise<ApiError> {
  let problem: ProblemDetails = { status: response.status, title: response.statusText };
  try {
    const body = (await response.json()) as Partial<ProblemDetails>;
    problem = { ...problem, ...body, status: response.status };
  } catch {
    // keine JSON-Antwort – Statuszeile genügt
  }
  return new ApiError(response.status, problem);
}

export class ApiClient {
  private connection: Promise<BackendConnection> | null = null;

  constructor(
    private readonly resolver: () => Promise<BackendConnection> = resolveConnection,
    private readonly fetchImpl: typeof fetch = (...args) => fetch(...args),
  ) {}

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    this.connection ??= this.resolver();
    const { baseUrl, token } = await this.connection;
    const init: RequestInit = {
      method: options.method ?? "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/json",
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
      ...(options.signal ? { signal: options.signal } : {}),
    };
    const response = await this.fetchImpl(buildUrl(baseUrl, path, options.query), init);
    if (!response.ok) throw await toError(response);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }
}

export const apiClient = new ApiClient();
