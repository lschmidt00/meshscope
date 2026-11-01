/**
 * Ermittelt Basis-URL und Token des lokalen Backends.
 *
 * - Desktop-App (Tauri): Die Shell startet das Backend und liefert beides über den Befehl
 *   `get_backend_connection` (siehe docs/01-systemplanung.md, 3.3).
 * - Entwicklung im Browser: Vite leitet `/api` an das Backend weiter; der Token kommt aus
 *   `VITE_FMO_API_TOKEN` (.env.development.local).
 */
export interface BackendConnection {
  baseUrl: string;
  token: string;
}

interface TauriInternals {
  invoke: <T>(command: string, args?: Record<string, unknown>) => Promise<T>;
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: TauriInternals;
  }
}

export class ConnectionError extends Error {
  override name = "ConnectionError";
}

export async function resolveConnection(): Promise<BackendConnection> {
  const tauri = window.__TAURI_INTERNALS__;
  if (tauri) {
    try {
      const connection = await tauri.invoke<BackendConnection>("get_backend_connection");
      return { baseUrl: connection.baseUrl.replace(/\/$/, ""), token: connection.token };
    } catch (error) {
      // Tauri liefert Fehler der Rust-Seite als einfachen Text.
      throw new ConnectionError(error instanceof Error ? error.message : String(error));
    }
  }
  const token = import.meta.env.VITE_FMO_API_TOKEN as string | undefined;
  if (!token) {
    throw new ConnectionError(
      "Kein API-Token konfiguriert. Für die Entwicklung VITE_FMO_API_TOKEN in frontend/.env.development.local " +
        "setzen und das Backend mit demselben FMO_API_TOKEN starten.",
    );
  }
  return { baseUrl: "", token };
}
