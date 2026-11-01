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

  private async send(path: string, options: RequestOptions, accept: string): Promise<Response> {
    try {
      return await this.sendOnce(path, options, accept);
    } catch (error) {
      // Netzwerkfehler (fetch wirft TypeError): Das Backend wurde evtl. von der Desktop-Shell
      // neu gestartet und lauscht auf einem neuen Port – Verbindung einmal neu ermitteln.
      if (!(error instanceof TypeError) || options.signal?.aborted) throw error;
      this.connection = null;
      return this.sendOnce(path, options, accept);
    }
  }

  private async sendOnce(path: string, options: RequestOptions, accept: string): Promise<Response> {
    const pending = (this.connection ??= this.resolver());
    let connection: BackendConnection;
    try {
      connection = await pending;
    } catch (error) {
      // Fehlgeschlagene Ermittlung nicht zwischenspeichern – der nächste Aufruf versucht es neu.
      if (this.connection === pending) this.connection = null;
      throw error;
    }
    const { baseUrl, token } = connection;
    const init: RequestInit = {
      method: options.method ?? "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: accept,
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
      ...(options.signal ? { signal: options.signal } : {}),
    };
    const response = await this.fetchImpl(buildUrl(baseUrl, path, options.query), init);
    if (!response.ok) throw await toError(response);
    return response;
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const response = await this.send(path, options, "application/json");
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  /** Lädt eine Datei (z. B. PDF) mit Authentifizierung; der Name stammt aus Content-Disposition. */
  async download(path: string, fallbackName: string): Promise<DownloadedFile> {
    const response = await this.send(path, {}, "*/*");
    return {
      blob: await response.blob(),
      filename: filenameFrom(response.headers.get("Content-Disposition")) ?? fallbackName,
    };
  }
}

export interface DownloadedFile {
  blob: Blob;
  filename: string;
}

/** Dateiname aus `Content-Disposition` (RFC 6266, `filename*` hat Vorrang). */
export function filenameFrom(header: string | null): string | null {
  if (!header) return null;
  const extended = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (extended?.[1]) {
    try {
      return decodeURIComponent(extended[1].trim());
    } catch {
      return null;
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain?.[1]?.trim() ?? null;
}

export const apiClient = new ApiClient();
