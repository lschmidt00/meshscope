# FRITZ! Mesh Optimizer – Frontend

React · TypeScript (strict) · Tailwind CSS 4 · TanStack Query · React Flow · Recharts · Vite

Die Oberfläche läuft später in der Tauri-Desktop-App (Phase 10). Für die Entwicklung läuft sie
im Browser gegen das lokale Backend. Hintergründe: [`../docs/07-frontend.md`](../docs/07-frontend.md).

## Entwicklung

Voraussetzungen: Node.js 22, Backend eingerichtet (siehe `../backend/README.md`).

1. Einen Token festlegen (mindestens 32 Zeichen) und das Backend damit starten:

   ```bash
   cd ../backend && FMO_API_TOKEN=<token> uv run fmo-backend --port 8000
   ```

2. Im Frontend `.env.development.local` anlegen (wird nur vom Entwicklungsserver gelesen, nie in Produktions-Builds übernommen) (Vorlage: `.env.example`) mit `VITE_FMO_API_TOKEN=<token>`.

3. Frontend starten und <http://localhost:5173> öffnen:

   ```bash
   npm install
   npm run dev
   ```

Vite leitet `/api` an `http://127.0.0.1:8000` weiter – CORS-Einstellungen sind nicht nötig.

| Aufgabe | Befehl |
|---|---|
| Entwicklungsserver | `npm run dev` |
| Typprüfung | `npm run typecheck` |
| Tests (Vitest + Testing Library) | `npm test` |
| Produktions-Build | `npm run build` |
| API-Typen neu erzeugen | `../scripts/gen-api-client.sh` |

## Aufbau

```
src/
├── main.tsx                 Einstieg: QueryClient, ApiProvider
├── App.tsx                  Netzwerkauswahl → Einrichtung oder Dashboard
├── api/
│   ├── openapi.json         Schema des Backends (generiert)
│   ├── schema.d.ts          TypeScript-Typen (generiert mit openapi-typescript)
│   ├── types.ts             Kurznamen der Typen
│   ├── connection.ts        Basis-URL + Token (Tauri-Shell bzw. .env.development.local)
│   ├── client.ts            fetch-Wrapper, RFC-9457-Fehler als ApiError
│   ├── endpoints.ts         typisierte Endpunkte
│   ├── context.tsx          ApiProvider (in Tests austauschbar)
│   └── hooks.ts             TanStack-Query-Hooks
├── features/
│   ├── setup/               Assistent: suchen → auswählen → verbinden
│   ├── dashboard/           Übersicht eines Netzwerks
│   ├── health/              Kennzahl, Teilbewertungen, Verlauf
│   ├── topology/            Mesh-Graph (React Flow) + reine Elementaufbereitung
│   ├── recommendations/     Empfehlungen, Standortberatung
│   └── devices/             Geräteliste
├── shared/
│   ├── components/ui.tsx    Card, Button, Spinner, ErrorBox, StatusBadge
│   └── lib/                 Bezeichnungen, Qualitätsstufen, Baum-Layout
└── test/                    Fake-API, Render-Helfer, Fixtures aus dem echten Backend
```
