# FRITZ! Mesh Optimizer

Lokale Desktop-Anwendung zur Analyse, Bewertung und Optimierung von FRITZ!Box-Mesh-Netzwerken –
ohne Cloud, ohne Telemetrie.

> **Status:** Phasen 1–10 abgeschlossen (Erkennung, Topologie, Health-Score, Oberfläche, Verlauf, Empfehlungen, PDF-Berichte, Desktop-App mit Windows-Installer). Offen: Härtung und Release (11).

![Dashboard](docs/images/dashboard-hell.png) Siehe [Roadmap](docs/01-systemplanung.md#9-entwicklungs-roadmap).

## Komponenten

| Ordner | Inhalt | Status |
|---|---|---|
| [`backend/`](backend/) | Python 3.12 · FastAPI · SQLAlchemy · SQLite · fritzconnection | Erkennung, Topologie, Health-Score, Empfehlungen, PDF-Berichte |
| [`frontend/`](frontend/) | React · TypeScript · Tailwind · React Flow · Recharts | Dashboard lauffähig |
| [`desktop/`](desktop/) | Tauri 2 (Windows-Shell, startet das Backend als Sidecar) | lauffähig, Installer per CI ([Details](docs/10-desktop-app.md)) |
| [`docs/`](docs/) | Architektur, Entscheidungen, Formeln ([PDF-Berichte](docs/09-pdf-berichte.md)) | laufend |

## Schnellstart Backend

```bash
cd backend
uv sync --extra dev          # legt .venv nach uv.lock an (nach jedem Update erneut ausführen)
uv run pytest
uv run fmo-backend --port 8000
uv run fmo-discover          # FRITZ!-Geräte im eigenen Netz suchen
uv run fmo-discover --ip 192.168.178.1 --report bericht.pdf   # PDF-Bericht der aktuellen Messung
```

## Oberfläche (Entwicklung)

```bash
cd backend && FMO_API_TOKEN=<mind. 32 Zeichen> uv run fmo-backend --port 8000
```
```bash
cd frontend && echo "VITE_FMO_API_TOKEN=<derselbe Token>" > .env.development.local && npm install && npm run dev
```

Dann <http://localhost:5173> öffnen.

## Desktop-App und Windows-Installer

```powershell
.\scripts\build-release.ps1      # Windows: Sidecar + Frontend + Installer (NSIS/MSI)
```

Alternativ in GitHub unter *Actions → Desktop-Installer → Run workflow*; die Installer liegen
danach als Artefakt bereit. Details: [docs/10-desktop-app.md](docs/10-desktop-app.md).

Details: [backend/README.md](backend/README.md) · [frontend/README.md](frontend/README.md) · Architektur: [docs/01-systemplanung.md](docs/01-systemplanung.md)
