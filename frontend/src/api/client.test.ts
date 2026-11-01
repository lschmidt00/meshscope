import { afterEach, describe, expect, it, vi } from "vitest";

import { createFakeApi, jsonResponse } from "../test/utils";
import { ApiClient, ApiError } from "./client";
import { ConnectionError, resolveConnection } from "./connection";

describe("ApiClient", () => {
  it("sendet Token, JSON-Body und Query-Parameter", async () => {
    const api = createFakeApi({ "POST /networks/1/recommendations/refresh": { ok: true } });
    await api.client.request("/networks/1/recommendations/refresh", {
      method: "POST",
      body: { a: 1 },
      query: { refresh_topology: true, status: ["open", "done"], skip: undefined },
    });
    const [request] = api.requests;
    expect(request!.headers.Authorization).toBe("Bearer test-token");
    expect(request!.headers["Content-Type"]).toBe("application/json");
    expect(request!.body).toEqual({ a: 1 });
    expect(request!.query.getAll("status")).toEqual(["open", "done"]);
    expect(request!.query.get("refresh_topology")).toBe("true");
    expect(request!.query.has("skip")).toBe(false);
  });

  it("wandelt Problem Details in ApiError", async () => {
    const api = createFakeApi({
      "GET /x": { status: 502, body: { status: 502, code: "device_unreachable", detail: "weg", request_id: "r1" } },
    });
    const error = await api.client.request("/x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("device_unreachable");
    expect((error as ApiError).message).toBe("weg");
    expect((error as ApiError).problem.request_id).toBe("r1");
  });

  it("verträgt Antworten ohne JSON und 204", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(new Response("kaputt", { status: 500, statusText: "Server Error" }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const client = new ApiClient(async () => ({ baseUrl: "http://127.0.0.1:9", token: "t" }), fetchImpl);
    const error = (await client.request("/a").catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(500);
    expect(error.message).toBe("Server Error");
    await expect(client.request("/b", { method: "DELETE" })).resolves.toBeUndefined();
    expect(fetchImpl.mock.calls[1]![0]).toBe("http://127.0.0.1:9/api/v1/b");
  });

  it("löst die Verbindung nur einmal auf", async () => {
    const resolver = vi.fn(async () => ({ baseUrl: "", token: "t" }));
    const fetchImpl = vi.fn(async () => jsonResponse(200, {}));
    const client = new ApiClient(resolver, fetchImpl);
    await client.request("/a");
    await client.request("/b");
    expect(resolver).toHaveBeenCalledTimes(1);
  });

  it("ermittelt die Verbindung nach einem Netzwerkfehler einmal neu", async () => {
    const resolver = vi
      .fn()
      .mockResolvedValueOnce({ baseUrl: "http://127.0.0.1:1", token: "t" })
      .mockResolvedValueOnce({ baseUrl: "http://127.0.0.1:2", token: "t" });
    const fetchImpl = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    const client = new ApiClient(resolver, fetchImpl);
    await expect(client.request("/a")).resolves.toEqual({ ok: true });
    expect(resolver).toHaveBeenCalledTimes(2);
    expect(fetchImpl.mock.calls[1]![0]).toBe("http://127.0.0.1:2/api/v1/a");
  });

  it("wiederholt nicht endlos und nicht bei Abbruch", async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const client = new ApiClient(async () => ({ baseUrl: "", token: "t" }), fetchImpl);
    await expect(client.request("/a")).rejects.toThrow("Failed to fetch");
    expect(fetchImpl).toHaveBeenCalledTimes(2);

    const controller = new AbortController();
    controller.abort();
    fetchImpl.mockClear();
    await expect(client.request("/a", { signal: controller.signal })).rejects.toThrow();
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("speichert eine fehlgeschlagene Verbindungsermittlung nicht", async () => {
    const resolver = vi
      .fn()
      .mockRejectedValueOnce(new Error("Backend startet noch"))
      .mockResolvedValueOnce({ baseUrl: "", token: "t" });
    const client = new ApiClient(resolver, vi.fn(async () => jsonResponse(200, {})));
    await expect(client.request("/a")).rejects.toThrow("Backend startet noch");
    await expect(client.request("/a")).resolves.toEqual({});
    expect(resolver).toHaveBeenCalledTimes(2);
  });
});

describe("resolveConnection", () => {
  afterEach(() => {
    delete window.__TAURI_INTERNALS__;
    vi.unstubAllEnvs();
  });

  it("nutzt die Tauri-Shell, wenn vorhanden", async () => {
    window.__TAURI_INTERNALS__ = {
      invoke: vi.fn(async () => ({ baseUrl: "http://127.0.0.1:53127/", token: "abc" })) as never,
    };
    await expect(resolveConnection()).resolves.toEqual({ baseUrl: "http://127.0.0.1:53127", token: "abc" });
  });

  it("wandelt Fehler der Tauri-Shell in ConnectionError", async () => {
    window.__TAURI_INTERNALS__ = {
      invoke: vi.fn(async () => {
        throw "Das Backend ist nicht rechtzeitig gestartet.";
      }) as never,
    };
    const error = await resolveConnection().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ConnectionError);
    expect((error as Error).message).toBe("Das Backend ist nicht rechtzeitig gestartet.");

    window.__TAURI_INTERNALS__ = {
      invoke: vi.fn(async () => {
        throw new Error("ipc");
      }) as never,
    };
    await expect(resolveConnection()).rejects.toThrow("ipc");
  });

  it("nutzt in der Entwicklung VITE_FMO_API_TOKEN", async () => {
    vi.stubEnv("VITE_FMO_API_TOKEN", "dev-token");
    await expect(resolveConnection()).resolves.toEqual({ baseUrl: "", token: "dev-token" });
  });

  it("meldet fehlende Konfiguration verständlich", async () => {
    vi.stubEnv("VITE_FMO_API_TOKEN", "");
    await expect(resolveConnection()).rejects.toBeInstanceOf(ConnectionError);
  });
});
