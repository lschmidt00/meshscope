/** Test-Hilfen: gefälschte API (Routen → Antworten) und Render mit allen Providern. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { ApiClient } from "../api/client";
import { ApiProvider } from "../api/context";

export interface RecordedRequest {
  method: string;
  path: string;
  query: URLSearchParams;
  body: unknown;
  headers: Record<string, string>;
}

type Handler = (request: RecordedRequest) => { status?: number; body?: unknown } | unknown;

export function createFakeApi(routes: Record<string, Handler | unknown>) {
  const requests: RecordedRequest[] = [];
  const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const request: RecordedRequest = {
      method,
      path,
      query: url.searchParams,
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
      headers: (init?.headers ?? {}) as Record<string, string>,
    };
    requests.push(request);
    const key = `${method} ${path}`;
    if (!(key in routes)) {
      return jsonResponse(404, { status: 404, code: "not_found", detail: `Keine Route für ${key}` });
    }
    const route = routes[key];
    const result = typeof route === "function" ? (route as Handler)(request) : route;
    if (result instanceof Response) return result;
    if (result && typeof result === "object" && "status" in result && typeof result.status === "number") {
      const { status, body } = result as { status: number; body?: unknown };
      return status === 204 ? new Response(null, { status }) : jsonResponse(status, body);
    }
    return jsonResponse(200, result);
  });
  const client = new ApiClient(async () => ({ baseUrl: "", token: "test-token" }), fetchImpl as typeof fetch);
  return { client, requests, fetchImpl };
}

export function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function renderWithProviders(ui: ReactElement, client: ApiClient) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <ApiProvider client={client}>{ui}</ApiProvider>
      </QueryClientProvider>,
    ),
  };
}
