# MeshScope für FRITZ!Box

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

## Sicherheit und Datenschutz

- Die App liest nur (TR-064) und ändert keine Einstellungen der FRITZ!Box.
- Alle Daten bleiben lokal, es gibt keine Cloud und keine Telemetrie. Das Passwort liegt in der
  Anmeldeinformationsverwaltung des Betriebssystems.
- Bei aktiviertem TLS wird das selbstsignierte Zertifikat der FRITZ!Box nicht geprüft; die
  Anmeldung ist durch HTTP-Digest dennoch geschützt. Zertifikats-Pinning ist geplant.

Sicherheitslücken bitte vertraulich melden: [SECURITY.md](SECURITY.md) · Mitmachen:
[CONTRIBUTING.md](CONTRIBUTING.md) · English: [README.en.md](README.en.md)

## Code signing policy

Die Windows-Installer werden über die SignPath Foundation signiert, sobald sie das Projekt
aufgenommen hat. Details, Rollen und Datenschutzhinweis: [Code signing policy](CODE_SIGNING_POLICY.md).

## Lizenz und Marken

[MIT](LICENSE). FRITZ! und FRITZ!Box sind Marken der AVM GmbH. Dieses Projekt ist ein
unabhängiges Community-Projekt und steht in keiner Verbindung zu AVM; es wird von AVM weder
unterstützt noch geprüft.
