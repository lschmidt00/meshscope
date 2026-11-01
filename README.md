# FRITZ! Mesh Optimizer

Lokale Desktop-Anwendung zur Analyse, Bewertung und Optimierung von FRITZ!Box-Mesh-Netzwerken –
ohne Cloud, ohne Telemetrie.

> **Status:** Phasen 1–8 abgeschlossen (Erkennung, Topologie, Health-Score, Oberfläche, Verlauf, Empfehlungen). Offen: PDF-Berichte (9), Desktop-App (10), Härtung (11).

![Dashboard](docs/images/dashboard-hell.png) Siehe [Roadmap](docs/01-systemplanung.md#9-entwicklungs-roadmap).

## Komponenten

| Ordner | Inhalt | Status |
|---|---|---|
| [`backend/`](backend/) | Python 3.12 · FastAPI · SQLAlchemy · SQLite · fritzconnection | Erkennung, Topologie, Health-Score, Empfehlungen |
| [`frontend/`](frontend/) | React · TypeScript · Tailwind · React Flow · Recharts | Dashboard lauffähig |
| `desktop/` | Tauri 2 (Windows-Shell, startet das Backend als Sidecar) | Phase 10 |
| [`docs/`](docs/) | Architektur, Entscheidungen, Formeln | laufend |

## Schnellstart Backend

```bash
cd backend
uv venv --python 3.12 && uv pip install -e ".[dev]"
uv run pytest
uv run fmo-backend --port 8000
uv run fmo-discover          # FRITZ!-Geräte im eigenen Netz suchen
```

## Oberfläche (Entwicklung)

```bash
cd backend && FMO_API_TOKEN=<mind. 32 Zeichen> uv run fmo-backend --port 8000
```
```bash
cd frontend && echo "VITE_FMO_API_TOKEN=<derselbe Token>" > .env.local && npm install && npm run dev
```

Dann <http://localhost:5173> öffnen.

Details: [backend/README.md](backend/README.md) · [frontend/README.md](frontend/README.md) · Architektur: [docs/01-systemplanung.md](docs/01-systemplanung.md)
