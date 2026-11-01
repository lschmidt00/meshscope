/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Entwicklung: Das Backend läuft separat (fmo-backend --port 8000). Der Proxy leitet /api
// dorthin weiter – so entfallen CORS-Einstellungen. In der Desktop-App (Tauri) liefert die
// Shell Basis-URL und Token zur Laufzeit (siehe src/api/connection.ts).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backend = env.FMO_BACKEND_URL ?? "http://127.0.0.1:8000";
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: { "/api": { target: backend, changeOrigin: true } },
    },
    build: { target: "es2022", sourcemap: true },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      css: false,
      restoreMocks: true,
    },
  };
});
