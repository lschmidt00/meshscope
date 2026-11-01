# FRITZ! Mesh Optimizer

Lokale Desktop-Anwendung zur Analyse, Bewertung und Optimierung von FRITZ!Box-Mesh-Netzwerken –
ohne Cloud, ohne Telemetrie.

> **Status:** Phasen 1–5 und 8 abgeschlossen (Erkennung, Topologie, Health-Score, Empfehlungen). Als Nächstes: Frontend (Phase 6). Siehe [Roadmap](docs/01-systemplanung.md#9-entwicklungs-roadmap).

## Komponenten

| Ordner | Inhalt | Status |
|---|---|---|
| [`backend/`](backend/) | Python 3.12 · FastAPI · SQLAlchemy · SQLite · fritzconnection | Erkennung, Topologie, Health-Score, Empfehlungen |
| `frontend/` | React · TypeScript · Tailwind · Recharts | Phase 6 |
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

Details: [backend/README.md](backend/README.md) · Architektur: [docs/01-systemplanung.md](docs/01-systemplanung.md)
