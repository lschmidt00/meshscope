# FRITZ! Mesh Optimizer – Backend

Lokaler HTTP-Dienst (FastAPI), der von der Tauri-Desktop-Shell als Sidecar gestartet wird.
Architektur und Hintergründe: [`../docs/01-systemplanung.md`](../docs/01-systemplanung.md).

## Entwicklung

Voraussetzung: Python 3.12 und [uv](https://docs.astral.sh/uv/).

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
```

| Aufgabe | Befehl |
|---|---|
| Tests + Coverage | `uv run pytest --cov` |
| Lint / Format | `uv run ruff check src tests` · `uv run ruff format src tests` |
| Typprüfung (strict) | `uv run mypy && uv run mypy tests` |
| Architekturregeln | `uv run lint-imports` |
| Server starten | `uv run fmo-backend --port 8000` |
| Neue Migration | `uv run alembic revision --autogenerate -m "beschreibung"` |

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

## Aufbau

```
src/fmo/
├── main.py                  CLI-Einstieg, Socket-Bind, Handshake, Uvicorn
├── core/                    Querschnitt: config, logging (mit Secret-Redaction), errors
├── domain/models/           Framework-freie Enums und Value Objects (MacAddress, MeshRole, …)
├── application/             Use Cases und Ports (ab Phase 3)
├── infrastructure/
│   └── persistence/         Database, ORM-Modelle, UTCDateTime, Alembic-Migrationen
└── api/                     App-Factory, Middleware, Problem Details, Token-Auth, Router, Schemas
```

## Endpunkte (Phase 2)

| Methode | Pfad | Auth | Beschreibung |
|---|---|---|---|
| GET | `/api/v1/health` | nein | Prüft Datenbank und Schema-Stand; `503` bei Problemen |
| GET | `/api/v1/system/info` | ja | Version, Plattform, Datenverzeichnis, Schema-Revision |
| GET | `/api/v1/openapi.json`, `/api/v1/docs` | nein | API-Schema / Swagger UI |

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
| **`httpx` statt `httpx2`** für den TestClient | Starlette 1.x empfiehlt `httpx2`; das Paket wird erst nach Prüfung übernommen, die Deprecation-Warnung ist gezielt gefiltert. |
