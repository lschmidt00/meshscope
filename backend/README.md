# FRITZ! Mesh Optimizer – Backend

Lokaler HTTP-Dienst (FastAPI), der von der Tauri-Desktop-Shell als Sidecar gestartet wird.
Architektur und Hintergründe: [`../docs/01-systemplanung.md`](../docs/01-systemplanung.md).

## Entwicklung

Voraussetzung: Python 3.12 und [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev
```

| Aufgabe | Befehl |
|---|---|
| Tests + Coverage | `uv run pytest --cov` |
| Lint / Format | `uv run ruff check src tests` · `uv run ruff format src tests` |
| Typprüfung (strict) | `uv run mypy && uv run mypy tests` |
| Architekturregeln | `uv run lint-imports` |
| Server starten | `uv run fmo-backend --port 8000` |
| Geräte im Netz suchen (CLI) | `uv run fmo-discover` · `uv run fmo-discover --ip 192.168.178.1 --user fmo` |
| Mesh-Baum / anonymer Export | `uv run fmo-discover --ip … --user … --topology` · `… --export-mesh mesh.json` |
| Health-Score | `uv run fmo-discover --ip … --user … --health` |
| Empfehlungen | `uv run fmo-discover --ip … --user … --recommendations` |
| PDF-Bericht (Momentaufnahme) | `uv run fmo-discover --ip … --user … --report bericht.pdf [--anonymize]` |
| Einzeldatei für die Desktop-App | `../scripts/build-sidecar.sh` (PyInstaller, siehe `packaging/`) |
| Neue Migration | `uv run alembic revision --autogenerate -m "beschreibung"` |

Die Desktop-Shell startet das Backend mit `--port 0 --token-stdin --exit-with-parent`
(Token über stdin; Beenden, sobald stdin geschlossen wird), siehe
[docs/10-desktop-app.md](../docs/10-desktop-app.md).

Beim Start schreibt der Server **eine** JSON-Zeile nach stdout (Handshake für Tauri), z. B.
`{"event": "ready", "host": "127.0.0.1", "port": 8000, "version": "0.1.0", "token": "…"}`.
Mit dem Token sind die geschützten Endpunkte aufrufbar:

```bash
curl http://127.0.0.1:8000/api/v1/health
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8000/api/v1/system/info
```

Interaktive API-Doku: `http://127.0.0.1:8000/api/v1/docs`

## Konfiguration

Alle Einstellungen über Umgebungsvariablen mit Präfix `FMO_` (oder `.env`), CLI-Argumente haben Vorrang.

| Variable | Standard | Bedeutung |
|---|---|---|
| `FMO_HOST` | `127.0.0.1` | Bind-Adresse (nur Loopback empfohlen) |
| `FMO_PORT` | `0` | Port; `0` = automatisch |
| `FMO_API_TOKEN` | – | Fester Token (≥ 32 Zeichen); sonst zufällig erzeugt |
| `FMO_DATA_DIR` | `%LOCALAPPDATA%\FritzMeshOptimizer` | Datenbank, Logs, Berichte |
| `FMO_DATABASE_URL` | SQLite im Datenverzeichnis | SQLAlchemy-URL |
| `FMO_LOG_LEVEL` | `INFO` | Log-Level |
| `FMO_ENVIRONMENT` | `production` | `development` / `production` / `test` |
| `FMO_ALLOWED_HOSTS` | `127.0.0.1,localhost,tauri.localhost` | Erlaubte Host-Header |
| `FMO_CORS_ORIGINS` | Tauri-Origins | Für den Vite-Dev-Server z. B. `http://localhost:5173` ergänzen |
| `FMO_DISCOVERY_SSDP_TIMEOUT_S` | `3.0` | Wartezeit auf SSDP-Antworten |
| `FMO_DISCOVERY_MAX_PROBE_HOSTS` | `1024` | Größtes Subnetz für den TCP-Fallback-Scan |
| `FMO_TR064_TIMEOUT_S` | `10.0` | Timeout für TR-064-Aufrufe |
| `FMO_TR064_USE_TLS` | `false` | TR-064 über HTTPS :49443 (Zertifikat wird von fritzconnection nicht geprüft) |
| `FMO_CREDENTIAL_STORE` | `system` | `system` = Windows-Anmeldeinformationsverwaltung; `memory` nur für Tests |
| `FMO_MONITORING_ENABLED` | `true` | Automatische Messung aller Netzwerke |
| `FMO_MONITORING_INTERVAL_MINUTES` | `15` | Messintervall |
| `FMO_RETENTION_RAW_DAYS` / `_HOURLY_DAYS` | `7` / `365` | Aufbewahrung von Roh- bzw. Stundenwerten |

## Aufbau

```
src/fmo/
├── main.py                  Server-Einstieg, Socket-Bind, Handshake, Uvicorn
├── cli.py                   fmo-discover (Diagnose ohne Frontend)
├── composition.py           Composition Root: Adapter + Use Cases verdrahten (API & CLI)
├── core/                    Querschnitt: config, logging (mit Secret-Redaction), errors
├── domain/
│   ├── models/              Value Objects/Entitäten (MacAddress, DiscoveredDevice, Credentials, …)
│   ├── discovery/           Reine Fachlogik: Gerätetyp, Mesh-Rolle, MAC aus UDN, Firmware
│   ├── topology/            Klassifikation (Master/Repeater/Powerline …) und Graphaufbau
│   ├── scoring/             Health-Score: sechs Teilbewertungen, Gewichtung, Befunde
│   ├── placement/           Standortberatung je Repeater (relativ, Log-Distanz-Modell)
│   ├── monitoring/          Messwerte aus Topologie/Score, Aufbewahrungsregeln
│   └── recommendations/     17 Regeln, Nutzen-Simulation, Engine
├── application/
│   ├── ports/               Protocols: Discovery, TR-064, Credentials, Repositories, Clock
│   ├── use_cases/           DiscoverDevices, InspectDevice, RegisterNetwork, Refresh…, Queries
│   ├── jobs.py              Hintergrund-Jobs (Scans) mit Fortschritt
│   └── monitoring.py        Automatische, periodische Messung (asyncio)
├── infrastructure/
│   ├── discovery/           psutil-Interfaces, SSDP, DNS, TCP-Probe, tr64desc.xml, ARP-Cache
│   ├── fritz/               fritzconnection-Inspector, Mesh-Liste, Anonymisierung
│   ├── security/            keyring-Credential-Store
│   └── persistence/         Database, ORM, Repositories/Unit of Work, Alembic-Migrationen
└── api/                     App-Factory, Middleware, Problem Details, Token-Auth, Router, Schemas
```

## Endpunkte

| Methode | Pfad | Auth | Beschreibung |
|---|---|---|---|
| GET | `/api/v1/health` | nein | Prüft Datenbank und Schema-Stand; `503` bei Problemen |
| GET | `/api/v1/system/info` | ja | Version, Plattform, Datenverzeichnis, Schema-Revision |
| POST | `/api/v1/discovery/scans` | ja | Netzwerkscan als Job starten → `202` + `Location` |
| GET | `/api/v1/jobs/{id}` | ja | Fortschritt und Ergebnis eines Jobs |
| GET | `/api/v1/discovery/candidates` | ja | Ergebnis des letzten erfolgreichen Scans |
| POST | `/api/v1/discovery/inspect` | ja | Gerät + Mesh per TR-064 auslesen (nichts wird gespeichert) |
| POST | `/api/v1/networks` | ja | Netzwerk einrichten: auslesen, speichern, Zugangsdaten in Keyring (`201`/`200`) |
| GET | `/api/v1/networks`, `/api/v1/networks/{id}` | ja | Netzwerke |
| DELETE | `/api/v1/networks/{id}` | ja | Netzwerk inkl. Geräte, Messwerte und Zugangsdaten löschen |
| GET | `/api/v1/networks/{id}/devices` | ja | AVM-Geräte (Modell, Firmware, IP, MAC, Mesh-Rolle) |
| POST | `/api/v1/networks/{id}/devices/refresh` | ja | Geräte mit gespeicherten Zugangsdaten neu auslesen |
| POST | `/api/v1/networks/{id}/topology/refresh` | ja | Mesh-Topologie lesen und als Snapshot speichern |
| GET | `/api/v1/networks/{id}/topology` | ja | Aktuelle Topologie: Knoten (Typ, Eltern, Hops) und Verbindungen (Medium, Band, Raten, Signal) |
| GET | `/api/v1/networks/{id}/topology/snapshots[/{sid}]` | ja | Snapshot-Historie |
| POST | `/api/v1/networks/{id}/health-scores` | ja | Health-Score berechnen (`?refresh=true` liest die Topologie vorher neu) |
| GET | `/api/v1/networks/{id}/health-scores/latest` | ja | Letzter Score mit sechs Teilbewertungen und Befunden |
| GET | `/api/v1/networks/{id}/health-scores[/{sid}]` | ja | Score-Verlauf bzw. einzelner Score |
| POST | `/api/v1/networks/{id}/recommendations/refresh` | ja | Empfehlungen neu berechnen und mit gespeichertem Stand abgleichen |
| GET / PATCH | `/api/v1/networks/{id}/recommendations[/{rid}]` | ja | Empfehlungen abrufen bzw. als erledigt/verworfen markieren |
| GET | `/api/v1/networks/{id}/placement` | ja | Standortberatung für alle Repeater |
| GET | `/api/v1/networks/{id}/measurements[/catalog]` | ja | Zeitreihen der Messwerte bzw. verfügbare Metriken |
| GET / POST | `/api/v1/monitoring/status`, `/run`, `/retention` | ja | Automatische Messung: Status, sofort messen, Aufbewahrung |
| GET | `/api/v1/openapi.json`, `/api/v1/docs` | nein | API-Schema / Swagger UI |

Details: [Geräteerkennung](../docs/03-geraeteerkennung.md) · [Mesh-Topologie](../docs/04-mesh-topologie.md) · [Health-Score](../docs/05-health-score.md) · [Empfehlungen](../docs/06-empfehlungen.md) · [Verlauf](../docs/08-verlauf-und-messung.md)

Fehler werden als [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457)
(`application/problem+json`) mit stabilem `code` und `request_id` geliefert.

## Entscheidungen in Phase 2

| Entscheidung | Begründung |
|---|---|
| **Synchrones SQLAlchemy** statt `AsyncEngine` | SQLite hat genau einen Schreiber; FastAPI führt synchrone Endpunkte im Threadpool aus. Spart `aiosqlite` und hält Repositories einfach. |
| **Migrationen im Python-Paket** (`fmo/infrastructure/persistence/migrations`) statt `backend/migrations` | Werden so von PyInstaller ins Windows-Binary übernommen und beim Start automatisch eingespielt. |
| **Migrationen ohne Anwendungsimporte** | Alte Migrationen dürfen nicht brechen, wenn sich Anwendungscode ändert. Ein `render_item`-Hook sorgt bei Autogenerierung dafür. |
| **`UTCDateTime`-Spaltentyp** | SQLite kennt keine Zeitzonen; naive Werte werden abgelehnt, gelesene Werte sind immer UTC. |
| **Enums als Werte mit CHECK-Constraint** | Lesbare Daten in der DB; ungültige Werte werden auch bei Roh-SQL abgewiesen. |
| **Socket-Bind vor Uvicorn-Start** | Port `0` → der vom Betriebssystem gewählte Port steht vor dem Handshake fest. |
| **Logs nach stderr, stdout nur für den Handshake** | Die Tauri-Shell kann stdout zuverlässig parsen. |
| **Request-Middleware fängt unerwartete Fehler selbst ab** | Auch 500-Antworten tragen `request_id` und Problem-Details-Format, ohne interne Details zu verraten. |
| **Test-Schutz gegen vergessene Migrationen** | `test_schema_matches_orm_models` vergleicht ORM-Metadaten mit dem migrierten Schema. |
| **Composition Root als eigene Schicht** (`fmo.composition`) | API und CLI nutzen dieselbe Verdrahtung; Tests tauschen nur `Adapters` aus. |
| **Primärerkennung ohne Npcap** (SSDP, DNS, TCP-Probe, ARP-Cache) | Läuft ohne Administratorrechte; `scapy` bleibt optional (Planung A-3). |
| **MAC aus AVM-UDN** als Fallback | Ohne Anmeldung verfügbar; mit Anmeldung hat TR-064 Vorrang. |
| **Scans als Hintergrund-Job**, Ergebnis im Speicher | UI bleibt reaktiv; Persistenz der Jobs folgt mit der Historie (Phase 7). |
| **`RegisterNetwork` ist idempotent** | Erneutes Einrichten aktualisiert Zugangsdaten und Geräte statt `409`. |
| **`httpx` statt `httpx2`** für den TestClient | Starlette 1.x empfiehlt `httpx2`; das Paket wird erst nach Prüfung übernommen, die Deprecation-Warnung ist gezielt gefiltert. |
