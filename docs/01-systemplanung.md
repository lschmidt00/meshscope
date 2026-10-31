# FRITZ! Mesh Optimizer – Systemplanung (Phase 1)

| Feld | Wert |
|---|---|
| Dokumentstatus | Entwurf v1.0 – Basis für Phase 2–5 |
| Datum | 2026-10-31 |
| Geltungsbereich | Gesamtsystem (Backend, Frontend, Desktop-Shell, Build) |

---

## 0. Anforderungsanalyse

### 0.1 Funktionale Anforderungen

| ID | Anforderung | Priorität | Phase |
|---|---|---|---|
| F-01 | FRITZ!Boxen im lokalen Netz automatisch erkennen | Muss | 3 |
| F-02 | FRITZ!Repeater und Powerline-Adapter erkennen | Muss | 3/4 |
| F-03 | Geräteinformationen auslesen (Modell, Firmware, IP, MAC, Mesh-Rolle) | Muss | 3 |
| F-04 | Mesh-Topologie (Knoten + Verbindungen) ermitteln und visualisieren | Muss | 4 / 6 |
| F-05 | WLAN-Leistung je Link und je Client bewerten | Muss | 5 |
| F-06 | Kanalbelegung (eigene + Nachbarnetze) analysieren | Muss | 5 |
| F-07 | Health-Score 0–100 mit nachvollziehbarer Herleitung | Muss | 5 |
| F-08 | Optimierungsempfehlungen generieren | Muss | 8 |
| F-09 | Standortempfehlungen für Repeater | Soll | 8 |
| F-10 | Historische Messdaten speichern, Trends darstellen | Muss | 7 |
| F-11 | PDF-Berichte erzeugen | Muss | 9 |
| F-12 | Smart-Home-Geräte (DECT/AHA) inventarisieren | Kann | später |

### 0.2 Nicht-funktionale Anforderungen

| ID | Anforderung | Konsequenz für die Architektur |
|---|---|---|
| NF-01 | Läuft lokal unter Windows 10/11 (x64) | Python-Backend wird als Sidecar-Binary (PyInstaller) in Tauri gebündelt |
| NF-02 | Keine Cloud-Dienste, keine Telemetrie | Alle Daten in lokaler SQLite; keine externen HTTP-Aufrufe außer zu Geräten im LAN |
| NF-03 | Zugangsdaten sicher speichern | Windows Credential Manager via `keyring`, nie im Klartext in DB/Logs |
| NF-04 | Standardmäßig nur lesend | Schreibende TR-064-Aktionen (z. B. Kanalwechsel) erst später, nur mit expliziter Bestätigung |
| NF-05 | Robust gegen Firmware-Unterschiede | Adapter-Schicht mit Fähigkeitserkennung („Capabilities“) statt fester Annahmen |
| NF-06 | Testbar ohne echte Hardware | Ports & Adapters; Fake-Adapter mit aufgezeichneten Antworten (Fixtures) |
| NF-07 | Nachvollziehbare Bewertungen | Score-Berechnung als reine Domänenfunktion, Teil-Scores + Begründung werden persistiert |
| NF-08 | Wartbarkeit | Clean Architecture, strikte Typisierung (mypy strict, TS strict), CI mit Lint/Test |

### 0.3 Getroffene Annahmen und Entscheidungen bei fehlenden Informationen

| # | Offener Punkt | Entscheidung | Begründung |
|---|---|---|---|
| A-1 | Wie kommen Nachbar-WLANs (Kanalbelegung) ins System? TR-064 bietet keine offizielle Nachbar-AP-Liste. | Zwei Quellen: (1) FRITZ!OS-Weboberfläche (`data.lua`, Seite „Funkkanal“) als **optionaler, als inoffiziell markierter** Adapter; (2) lokaler Windows-Scan via `netsh wlan show networks mode=bssid` als Fallback. | Robust, wenn eine Quelle wegfällt; Unofficial-API klar isoliert. |
| A-2 | `netifaces` ist seit 2021 archiviert, keine Wheels für Python 3.12/Windows. | **Ersetzt durch `psutil.net_if_addrs()` / `psutil.net_if_stats()`** (+ `ipaddress` aus der Stdlib). | Ein nicht baubares Paket gefährdet den Windows-Build. psutil ist ohnehin im Stack. |
| A-3 | `scapy` benötigt unter Windows Npcap (Admin-Installation). | ARP-Scan ist **optional**; Primärerkennung über SSDP/UPnP + `fritz.box`-DNS + TR-064-Probe, die ohne Npcap funktionieren. | App muss ohne Admin-Rechte nutzbar sein. |
| A-4 | `pyfritzhome` adressiert Smart-Home (AHA), nicht Mesh. | Nur als optionaler Adapter für F-12. | Kein Einfluss auf Kernfunktionen. |
| A-5 | PDF-Bibliothek nicht vorgegeben. | **ReportLab** (inkl. `reportlab.graphics` für Diagramme). | Reine Python-Wheels für Windows; WeasyPrint bräuchte GTK-Laufzeit. |
| A-6 | Migrationen nicht vorgegeben. | **Alembic**. | Standard zu SQLAlchemy; Schema-Updates bei App-Updates nötig. |
| A-7 | Periodische Messungen. | **APScheduler** (AsyncIOScheduler) im Backend-Prozess. | Kein externer Dienst, läuft im FastAPI-Lifespan. |
| A-8 | Grundriss für Standortempfehlung nicht verfügbar. | Empfehlungen **relativ** („näher an Gerät X“, „Richtung Raum mit schwachen Clients“), abgeleitet aus Link-Raten/Signalstärken; optional später Raum-Zuordnung durch Nutzer. | Ohne Positionsdaten ist keine absolute Ortung seriös möglich. |
| A-9 | Docker unter Windows kann LAN-Multicast (SSDP) nicht zuverlässig empfangen. | Docker dient **Entwicklung, CI und optionalem Headless-Betrieb auf Linux** (`network_mode: host`). Endnutzer-Distribution ist der Tauri-Installer. | Ehrliche technische Grenze, die sonst zu Fehlerberichten führt. |
| A-10 | Desktop-Framework-Version. | **Tauri 2.x** mit Sidecar-Mechanismus (`externalBin`). | Aktuelle Major-Version, offizieller Sidecar-Support. |

---

## 1. Zieldefinition

**Vision:** Ein Heimnetz-Besitzer oder IT-Dienstleister soll innerhalb von zwei Minuten verstehen, *wie gut* sein FRITZ!-Mesh funktioniert, *warum* es so funktioniert und *was konkret* er verbessern kann – ohne Netzwerk-Fachwissen und ohne Daten in eine Cloud zu geben.

**Messbare Ziele (Definition of Done für v1.0):**

1. Erkennung einer FRITZ!Box im Standardnetz (192.168.178.0/24) in < 10 s ohne Nutzereingabe.
2. Vollständige Mesh-Topologie (alle AVM-Knoten + Links) nach Eingabe der Zugangsdaten in < 15 s.
3. Health-Score mit sechs Teil-Scores und textlicher Begründung je Abzug.
4. Mindestens 10 regelbasierte Empfehlungstypen (Kanal, Band, Repeater-Position, Firmware, Bandbreite, …).
5. Messhistorie ≥ 90 Tage mit automatischer Verdichtung (Rohdaten 7 Tage, Stundenmittel danach).
6. PDF-Bericht mit Topologie, Score, Trends und Maßnahmenliste.
7. Testabdeckung Backend-Domäne ≥ 90 %, Gesamt ≥ 80 %.

**Nicht-Ziele v1.0:** Nicht-AVM-Mesh-Systeme, aktive Konfigurationsänderungen ohne Bestätigung, Mehrbenutzerbetrieb, Fernzugriff über das Internet.

---

## 2. Systemarchitektur

### 2.1 Architekturstil

**Clean Architecture (Ports & Adapters)** innerhalb eines **modularen Monolithen**, ausgeliefert als **Desktop-App mit lokalem HTTP-Backend**.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                         Windows-Desktop (Tauri 2 Shell)                       │
│  ┌──────────────────────────────────────┐    startet/überwacht   ┌──────────┐ │
│  │  WebView2: React + TS + Tailwind     │◄──── Port + Token ─────│ Rust Core│ │
│  │  Recharts, Topologie-Graph           │                        │ (Sidecar │ │
│  └──────────────────┬───────────────────┘                        │ Manager) │ │
│                     │ HTTP/WS  127.0.0.1:<random>                 └────┬─────┘ │
│                     │ Authorization: Bearer <session-token>            │spawn  │
│  ┌──────────────────▼──────────────────────────────────────────────────▼─────┐ │
│  │                  Python-Sidecar  (FastAPI / Uvicorn)                      │ │
│  │ ┌───────────────────────────────────────────────────────────────────────┐ │ │
│  │ │ Interface-Schicht: REST-Router, WebSocket, Pydantic-Schemas, Auth     │ │ │
│  │ └───────────────────────────────┬───────────────────────────────────────┘ │ │
│  │ ┌───────────────────────────────▼───────────────────────────────────────┐ │ │
│  │ │ Application-Schicht: Use Cases (RunDiscovery, BuildTopology,          │ │ │
│  │ │ CollectMeasurements, ComputeHealth, GenerateReport) + Ports (Protokolle)│ │
│  │ └───────────────────────────────┬───────────────────────────────────────┘ │ │
│  │ ┌───────────────────────────────▼───────────────────────────────────────┐ │ │
│  │ │ Domain-Schicht: Entitäten, Value Objects, TopologyBuilder,            │ │ │
│  │ │ HealthScorer, RecommendationEngine  (reines Python, keine I/O)        │ │ │
│  │ └───────────────────────────────────────────────────────────────────────┘ │ │
│  │ ┌───────────────────────────────────────────────────────────────────────┐ │ │
│  │ │ Infrastructure (implementiert Ports):                                 │ │ │
│  │ │  SSDP-Scanner │ TR-064 (fritzconnection) │ AHA (pyfritzhome)          │ │ │
│  │ │  ARP (scapy, opt.) │ psutil-Interfaces │ netsh-WLAN-Scan               │ │ │
│  │ │  SQLAlchemy-Repos │ keyring │ ReportLab │ APScheduler                  │ │ │
│  │ └───────┬───────────────────┬───────────────────┬───────────────────────┘ │ │
│  └─────────┼───────────────────┼───────────────────┼─────────────────────────┘ │
│            │                   │                   │                           │
│     ┌──────▼──────┐   ┌────────▼────────┐  ┌───────▼────────┐                  │
│     │ SQLite-DB   │   │ Windows         │  │ Logs (rotierend)│                 │
│     │ %LOCALAPPDATA%│ │ Credential Mgr  │  │ %LOCALAPPDATA%  │                 │
│     └─────────────┘   └─────────────────┘  └────────────────┘                  │
└────────────────────────────────────┬─────────────────────────────────────────┘
                                     │ LAN: SSDP 239.255.255.250:1900,
                                     │ TR-064 :49000 (HTTP) / :49443 (HTTPS)
                    ┌────────────────┼────────────────────────┐
              ┌─────▼──────┐  ┌──────▼──────┐  ┌──────────────▼─┐
              │ FRITZ!Box   │  │ FRITZ!Repeater│ │ FRITZ!Powerline │
              │ (Mesh Master)│ │ (Mesh Repeater)│ │                 │
              └─────────────┘  └─────────────┘  └─────────────────┘
```

### 2.2 Abhängigkeitsregel

```
interfaces ──► application ──► domain
infrastructure ──► application (implementiert Ports) ──► domain
domain ──► (nichts)
```

`domain` importiert weder FastAPI noch SQLAlchemy noch fritzconnection. Das wird per `import-linter` im CI erzwungen.

### 2.3 Architekturentscheidungen (ADR-Kurzform)

| ADR | Entscheidung | Alternativen | Begründung |
|---|---|---|---|
| ADR-001 | Python-Backend als **lokaler HTTP-Server-Sidecar** | Logik in Rust; Python über PyO3 einbetten | Vorgabe Python; fritzconnection existiert nur für Python; HTTP-Grenze macht Backend unabhängig testbar und auch headless/Docker lauffähig. |
| ADR-002 | **Clean Architecture** mit Ports als `typing.Protocol` | Klassische Schichtung ohne Inversion | Geräte-APIs sind volatil (Firmware). Austauschbare Adapter + hardwarefreie Tests. |
| ADR-003 | **Snapshot-Modell** für Topologie | Nur aktuellen Zustand halten | Historie und Vergleich („seit gestern ist Repeater X nur noch per 2,4 GHz angebunden“) sind Kernanforderung. |
| ADR-004 | **Schmale Messwert-Tabelle** (Langformat: Metrik + Wert) | Breite Tabelle je Messart | Neue Metriken ohne Migration; mit Indexen auf `(subject, metric, ts)` performant genug für Heimnetz-Datenmengen. |
| ADR-005 | SQLite im **WAL-Modus**, ein Writer | PostgreSQL | Kein Serverprozess, eine Datei, ideal für Desktop. WAL erlaubt parallele Lesezugriffe der API während des Schedulers. |
| ADR-006 | **Asynchrone Jobs** für Scans (Job-ID + WebSocket-Fortschritt) | Blockierende Requests | Scans dauern 5–30 s; UI muss reaktiv bleiben. fritzconnection ist synchron → Ausführung in `asyncio.to_thread`. |
| ADR-007 | **Session-Token + Bind auf 127.0.0.1** | Kein Auth, da lokal | Andere lokale Prozesse/Webseiten (DNS-Rebinding, CSRF) könnten sonst die API ansprechen. |
| ADR-008 | **Konfigurierbare Score-Gewichte**, versioniert | Hartkodiert | Nachvollziehbarkeit: jeder gespeicherte Score referenziert seine Algorithmus-Version. |
| ADR-009 | Frontend-State: **TanStack Query** für Server-State, kein Redux | Redux Toolkit | Fast der gesamte State ist Server-State; weniger Boilerplate. |
| ADR-010 | Topologie-Visualisierung mit **React Flow (@xyflow/react)** | D3 direkt, Recharts | Recharts kann keine Graphen; React Flow ist typisiert und React-nativ. Recharts bleibt für Zeitreihen/Balken. |

---

## 3. Komponentenübersicht

### 3.1 Backend (`backend/src/fmo/`)

| Komponente | Schicht | Verantwortung |
|---|---|---|
| `core.config` | Querschnitt | Typisierte Konfiguration (pydantic-settings), Pfade unter `%LOCALAPPDATA%\FritzMeshOptimizer` |
| `core.logging` | Querschnitt | Strukturiertes Logging (JSON-Datei + lesbare Konsole), Rotation, Secret-Redaction-Filter |
| `core.errors` | Querschnitt | Fehlerhierarchie (`DomainError`, `DeviceUnreachableError`, `AuthenticationError`, …) |
| `domain.models` | Domain | Entitäten/Value Objects: `Device`, `MeshNode`, `MeshLink`, `Client`, `WifiBand`, `Channel`, `Measurement`, `HealthScore` |
| `domain.topology` | Domain | `TopologyBuilder`: wandelt Rohdaten in typisierten Graphen, klassifiziert Rollen (Master, Mesh-Repeater, Router, Repeater, Powerline) |
| `domain.scoring` | Domain | `HealthScorer` mit sechs Teil-Scorern (Strategy-Pattern), reine Funktionen |
| `domain.recommendations` | Domain | Regelwerk (`Rule`-Protokoll), jede Regel liefert `Recommendation` mit Schweregrad, Begründung, Evidenz |
| `domain.placement` | Domain | Heuristik für Repeater-Standortempfehlungen |
| `application.ports` | Application | Protokolle: `DiscoveryPort`, `DeviceInfoPort`, `MeshTopologyPort`, `WifiPort`, `NeighborScanPort`, `CredentialStore`, Repositories, `ReportRenderer`, `Clock` |
| `application.use_cases` | Application | `RunDiscovery`, `RefreshTopology`, `CollectMeasurements`, `ComputeHealthScore`, `GenerateRecommendations`, `GenerateReport`, `PruneHistory` |
| `application.jobs` | Application | Job-Registry (Status, Fortschritt, Ergebnis), Event-Bus für WebSocket |
| `infrastructure.discovery` | Infra | `SsdpScanner` (asyncio-UDP), `DnsProbe` (`fritz.box`), `Tr064Probe` (`/tr64desc.xml`), `ArpScanner` (scapy, optional), `InterfaceEnumerator` (psutil) |
| `infrastructure.fritz` | Infra | `FritzConnectionFactory` (Verbindungs-Cache, Timeouts, TLS), `Tr064DeviceInfoAdapter`, `Tr064MeshAdapter` (Mesh-Liste über `Hosts1:X_AVM-DE_GetMeshListPath`), `Tr064WifiAdapter`, `WebUiChannelAdapter` (inoffiziell) |
| `infrastructure.wlan_local` | Infra | `NetshNeighborScanner` – Windows-WLAN-Scan des Analyse-PCs |
| `infrastructure.smarthome` | Infra | `PyFritzHomeAdapter` (optional) |
| `infrastructure.persistence` | Infra | SQLAlchemy-2.0-ORM-Modelle, Session-Management, Repositories, Alembic |
| `infrastructure.security` | Infra | `KeyringCredentialStore`, Token-Generierung, Zertifikats-Pinning (TOFU) |
| `infrastructure.reporting` | Infra | `ReportLabRenderer` |
| `infrastructure.scheduling` | Infra | APScheduler-Setup, periodische Messung/Bereinigung |
| `api` | Interface | FastAPI-App-Factory, Router, Schemas, Dependency-Injection-Container, Exception-Handler, Middleware |
| `main` | Einstieg | CLI-Entry (`fmo-backend --port 0 --token-file …`), Uvicorn-Start, Port-Handshake mit Tauri |

### 3.2 Frontend (`frontend/src/`)

| Komponente | Verantwortung |
|---|---|
| `api/` | Typisierter API-Client (aus OpenAPI generiert via `openapi-typescript`), Token-Injection |
| `features/discovery` | Scan starten, Fortschritt, gefundene Geräte, Zugangsdaten-Dialog |
| `features/topology` | Mesh-Graph (React Flow), Knotendetails, Link-Qualität farbcodiert |
| `features/health` | Score-Gauge, Teil-Scores, Abzugs-Begründungen, Trend (Recharts) |
| `features/wifi` | Kanalbelegung je Band (Balkendiagramm), Nachbarnetze, Clients |
| `features/recommendations` | Maßnahmenliste priorisiert, „erledigt“-Markierung |
| `features/history` | Zeitreihen beliebiger Metriken, Zeitraumwahl |
| `features/reports` | PDF erzeugen, Liste vorhandener Berichte |
| `features/settings` | Messintervall, Aufbewahrung, Score-Gewichte, Sprache |
| `shared/` | UI-Bausteine (Tailwind), Hooks, Formatierer, Fehlergrenzen |

### 3.3 Desktop-Shell (`desktop/src-tauri/`)

| Komponente | Verantwortung |
|---|---|
| `sidecar.rs` | Startet `fmo-backend.exe` mit `--port 0`, liest per stdout den gewählten Port, erzeugt Session-Token, beendet Prozess beim Schließen, Neustart bei Absturz (max. 3×) |
| `commands.rs` | Tauri-Command `get_backend_connection()` → `{baseUrl, token}` an das Frontend |
| `tauri.conf.json` | CSP (nur `http://127.0.0.1:*`), `externalBin`, Installer (NSIS/MSI), Updater deaktiviert (kein Cloud-Zwang) |

---

## 4. Datenmodell

### 4.1 Entity-Relationship-Diagramm

```mermaid
erDiagram
    MESH_NETWORK ||--o{ DEVICE : enthält
    MESH_NETWORK ||--o{ TOPOLOGY_SNAPSHOT : hat
    TOPOLOGY_SNAPSHOT ||--o{ SNAPSHOT_NODE : enthält
    TOPOLOGY_SNAPSHOT ||--o{ MESH_LINK : enthält
    DEVICE ||--o{ SNAPSHOT_NODE : "erscheint als"
    SNAPSHOT_NODE ||--o{ MESH_LINK : "Quelle/Ziel"
    DEVICE ||--o{ DEVICE_INTERFACE : besitzt
    DEVICE ||--o{ RADIO : besitzt
    RADIO ||--o{ NEIGHBOR_AP_OBSERVATION : sieht
    MESH_NETWORK ||--o{ MEASUREMENT : sammelt
    MESH_NETWORK ||--o{ HEALTH_SCORE : bewertet
    HEALTH_SCORE ||--o{ HEALTH_SCORE_COMPONENT : besteht_aus
    HEALTH_SCORE ||--o{ RECOMMENDATION : erzeugt
    MESH_NETWORK ||--o{ REPORT : dokumentiert
    MESH_NETWORK ||--o{ SCAN_JOB : "wird gescannt"
```

### 4.2 Tabellen

**`mesh_network`** – ein physisches Heimnetz (identifiziert über die MAC des Mesh-Masters)

| Spalte | Typ | Hinweis |
|---|---|---|
| id | INTEGER PK | |
| name | TEXT | vom Nutzer änderbar, Default „Heimnetz“ |
| master_mac | TEXT UNIQUE | normalisiert `AA:BB:CC:DD:EE:FF` |
| credential_ref | TEXT NULL | Schlüsselname im Credential Manager (kein Passwort!) |
| tls_fingerprint | TEXT NULL | SHA-256 des Box-Zertifikats (TOFU) |
| created_at / updated_at | DATETIME (UTC) | |

**`device`** – AVM-Infrastrukturgerät (Box, Repeater, Powerline)

| Spalte | Typ | Hinweis |
|---|---|---|
| id | INTEGER PK | |
| network_id | FK → mesh_network | |
| mac | TEXT | UNIQUE (network_id, mac) |
| ip_address | TEXT NULL | zuletzt bekannte IPv4 |
| hostname | TEXT NULL | |
| vendor | TEXT | „AVM“ |
| model | TEXT NULL | z. B. „FRITZ!Box 7590 AX“ |
| hardware_version | TEXT NULL | |
| firmware_version | TEXT NULL | z. B. „8.02“ |
| serial_number | TEXT NULL | |
| device_type | ENUM | `router`, `repeater`, `powerline`, `unknown` |
| mesh_role | ENUM | `master`, `repeater`, `none`, `unknown` |
| tr064_available | BOOL | |
| first_seen / last_seen | DATETIME | |

**`device_interface`** – physische Schnittstellen (LAN-Port, WLAN-Radio, PLC)

| Spalte | Typ |
|---|---|
| id, device_id FK, name, kind (`lan`/`wlan`/`plc`), mac, max_rate_mbps |

**`radio`** – WLAN-Funkmodul eines Geräts

| Spalte | Typ | Hinweis |
|---|---|---|
| id, device_id FK | | |
| band | ENUM | `2.4GHz`, `5GHz`, `6GHz` |
| ssid | TEXT | |
| channel | INTEGER | |
| channel_width_mhz | INTEGER NULL | 20/40/80/160 |
| standard | TEXT NULL | `ax`, `ac`, `n` |
| auto_channel | BOOL NULL | |
| tx_power_percent | INTEGER NULL | |
| updated_at | DATETIME | |

**`topology_snapshot`** – Zustand des Mesh zu einem Zeitpunkt

| Spalte | Typ |
|---|---|
| id, network_id FK, captured_at, source (`tr064_meshlist`/`hosts_fallback`), raw_hash (Duplikaterkennung), node_count, link_count |

**`snapshot_node`** – Knoten im Snapshot (Infrastruktur **und** Clients)

| Spalte | Typ | Hinweis |
|---|---|---|
| id, snapshot_id FK | | |
| device_id FK NULL | | gesetzt für AVM-Infrastruktur |
| mac, name, ip_address | | |
| node_kind | ENUM | `mesh_master`, `mesh_repeater`, `avm_router`, `repeater`, `powerline`, `client` |
| is_meshed | BOOL | |

**`mesh_link`** – Verbindung zwischen zwei Knoten

| Spalte | Typ | Hinweis |
|---|---|---|
| id, snapshot_id FK | | |
| source_node_id / target_node_id | FK → snapshot_node | Richtung: Uplink → Downlink |
| medium | ENUM | `wlan`, `lan`, `plc` |
| band | ENUM NULL | bei WLAN |
| rate_rx_mbps / rate_tx_mbps | REAL NULL | aktuelle Datenrate |
| max_rate_rx_mbps / max_rate_tx_mbps | REAL NULL | theoretisch maximal |
| signal_dbm | INTEGER NULL | falls verfügbar |
| is_backhaul | BOOL | Mesh-Infrastruktur-Link vs. Client-Link |

**`neighbor_ap_observation`** – fremde Access Points

| Spalte | Typ |
|---|---|
| id, network_id FK, observer_radio_id FK NULL, source (`fritz_webui`/`windows_netsh`), bssid, ssid, band, channel, channel_width_mhz, signal_dbm, observed_at |

**`measurement`** – Zeitreihe im Langformat (ADR-004)

| Spalte | Typ | Hinweis |
|---|---|---|
| id | INTEGER PK | |
| network_id | FK | |
| subject_type | ENUM | `device`, `link`, `client`, `radio`, `network` |
| subject_key | TEXT | stabiler Schlüssel, z. B. MAC oder `macA>macB` |
| metric | TEXT | z. B. `link.rate_tx_mbps`, `radio.client_count`, `client.signal_dbm`, `wan.down_kbps` |
| value | REAL | |
| unit | TEXT | |
| ts | DATETIME (UTC) | Index `(network_id, subject_key, metric, ts)` |
| resolution | ENUM | `raw`, `hourly` (für Verdichtung) |

**`health_score`**

| Spalte | Typ |
|---|---|
| id, network_id FK, snapshot_id FK, computed_at, total (0–100), grade (A–F), algorithm_version, weights_json |

**`health_score_component`**

| Spalte | Typ |
|---|---|
| id, health_score_id FK, category (`signal`, `channel`, `stability`, `load`, `roaming`, `interference`), score (0–100), weight, explanation, evidence_json |

**`recommendation`**

| Spalte | Typ |
|---|---|
| id, health_score_id FK, rule_id, severity (`info`/`low`/`medium`/`high`/`critical`), title, description, action, expected_gain_points, affected_subject_key, status (`open`/`done`/`dismissed`) |

**`scan_job`** – Nachvollziehbarkeit asynchroner Jobs

| Spalte | Typ |
|---|---|
| id (UUID), network_id NULL, kind, state (`queued`/`running`/`succeeded`/`failed`), progress (0–1), started_at, finished_at, error_code, error_message, result_json |

**`report`**

| Spalte | Typ |
|---|---|
| id, network_id FK, created_at, period_start, period_end, file_path, file_sha256, health_score_id FK |

**`app_setting`** – Key/Value (Messintervall, Aufbewahrung, Gewichte, Sprache)

**Aufbewahrung:** `measurement.raw` 7 Tage → stündlich verdichtet (avg/min/max als separate Metriken) → 365 Tage; Snapshots: nur bei Änderung (`raw_hash`) plus ein Snapshot pro Tag.

---

## 5. API-Struktur

Basis: `http://127.0.0.1:<port>/api/v1` – alle Endpunkte außer `/health` verlangen `Authorization: Bearer <token>`. Fehlerformat einheitlich nach **RFC 9457 (Problem Details)**.

| Methode | Pfad | Zweck | Antwort |
|---|---|---|---|
| GET | `/health` | Liveness/Readiness (DB, Scheduler) | `200 {status, version, db, uptime_s}` |
| GET | `/system/info` | App-Version, Python-Version, Netzwerkinterfaces des PCs | |
| POST | `/discovery/scans` | Discovery-Job starten (`{interfaces?, use_arp?}`) | `202 {job_id}` |
| GET | `/jobs/{job_id}` | Job-Status/Ergebnis | `ScanJob` |
| GET | `/discovery/candidates` | Gefundene, noch nicht verbundene FRITZ!-Geräte | `DiscoveredDevice[]` |
| POST | `/networks` | Netzwerk anlegen aus Kandidat + Zugangsdaten | `201 MeshNetwork` |
| PUT | `/networks/{id}/credentials` | Zugangsdaten setzen/ändern (→ Keyring) | `204` |
| POST | `/networks/{id}/credentials/test` | Login testen | `{ok, error?}` |
| GET | `/networks` / `/networks/{id}` | Netzwerke | |
| DELETE | `/networks/{id}` | inkl. Historie & Keyring-Eintrag | `204` |
| GET | `/networks/{id}/devices` | AVM-Geräte | `Device[]` |
| GET | `/devices/{id}` | Gerätedetails inkl. Radios | |
| POST | `/networks/{id}/topology/refresh` | Topologie-Job | `202 {job_id}` |
| GET | `/networks/{id}/topology` | Aktueller Graph `{nodes[], links[]}` | |
| GET | `/networks/{id}/topology/snapshots` | Snapshot-Liste (paginiert) | |
| GET | `/networks/{id}/topology/snapshots/{sid}` | Historischer Graph | |
| GET | `/networks/{id}/wifi/radios` | Radios mit Kanal/Breite | |
| GET | `/networks/{id}/wifi/channels` | Kanalbelegung je Band inkl. Nachbarn | `ChannelOccupancy[]` |
| GET | `/networks/{id}/clients` | WLAN/LAN-Clients mit Signal/Rate | |
| GET | `/networks/{id}/measurements` | Query: `metric`, `subject_key`, `from`, `to`, `resolution` | `TimeSeries` |
| POST | `/networks/{id}/health-scores` | Score neu berechnen | `201 HealthScore` |
| GET | `/networks/{id}/health-scores/latest` | Letzter Score mit Komponenten | |
| GET | `/networks/{id}/health-scores` | Score-Verlauf | |
| GET | `/networks/{id}/recommendations` | Filter `status`, `severity` | |
| PATCH | `/recommendations/{id}` | Status ändern | |
| POST | `/networks/{id}/reports` | PDF-Job starten (`{period_days}`) | `202 {job_id}` |
| GET | `/networks/{id}/reports` | Berichtsliste | |
| GET | `/reports/{id}/file` | PDF-Download (`application/pdf`) | |
| GET/PUT | `/settings` | App-Einstellungen | |
| WS | `/ws/events?token=…` | Events: `job.progress`, `job.finished`, `measurement.collected`, `topology.changed` | |

Versionierung über Pfad (`/v1`); OpenAPI-Schema ist Quelle für den generierten TypeScript-Client.

---

## 6. Sicherheitskonzept

### 6.1 Bedrohungsmodell (STRIDE, verkürzt)

| Bedrohung | Szenario | Gegenmaßnahme |
|---|---|---|
| Spoofing | Bösartige Webseite im Browser ruft `127.0.0.1:<port>` auf | Zufälliger Port, 256-Bit-Session-Token (nur Tauri kennt ihn), CORS nur `tauri://localhost` / `http://tauri.localhost`, Host-Header-Prüfung gegen DNS-Rebinding |
| Spoofing | Gefälschte „FRITZ!Box“ im LAN fängt Passwort ab | TR-064 bevorzugt über HTTPS :49443, Zertifikat-Fingerprint wird beim ersten Verbinden gezeigt und gepinnt (TOFU); Fingerprint-Wechsel → Warnung, kein automatisches Senden der Zugangsdaten. TR-064 nutzt Digest-Auth, das Passwort geht nie im Klartext über die Leitung. |
| Tampering | Manipulation der SQLite-Datei | Datei im Benutzerprofil (`%LOCALAPPDATA%`), ACLs des Nutzers; DB enthält keine Geheimnisse |
| Repudiation | – (Einzelplatz) | Strukturiertes Audit-Log für schreibende Aktionen (später) |
| Information Disclosure | Passwort in Logs/DB/Crash-Report | Passwörter nur im Windows Credential Manager (`keyring`, DPAPI-geschützt); Logging-Filter maskiert `password`, `sid`, `token`, `Authorization`; Pydantic `SecretStr`; keine Telemetrie |
| Information Disclosure | PDF enthält MACs/SSIDs | Option „Bericht anonymisieren“ (MAC-Hash, SSID kürzen) |
| Denial of Service | Scan überlastet Netz | Rate-Limits im Scanner (max. 64 parallele Probes), Timeouts, Messintervall ≥ 60 s |
| Elevation of Privilege | App verlangt Admin-Rechte | Läuft ohne Admin; nur der optionale ARP-Scan setzt Npcap voraus |

### 6.2 Prinzipien

- **Least Privilege:** Empfehlung im UI, einen eigenen FRITZ!Box-Benutzer nur mit der Berechtigung „FRITZ!Box Einstellungen“ anzulegen (für TR-064 nötig) – dokumentiert im Onboarding.
- **Read-only by default:** Use Cases rufen in v1.0 ausschließlich lesende TR-064-Aktionen auf. Eine Allowlist im `FritzConnectionFactory` blockiert alle anderen Aktionen technisch.
- **Supply Chain:** Gepinnte Abhängigkeiten (`uv.lock`, `package-lock.json`), `pip-audit` und `npm audit` im CI, signierter Installer.
- **Eingabevalidierung:** Alle API-Eingaben über Pydantic; IP-Ziele werden auf private Bereiche (RFC 1918, Link-Local) beschränkt → Backend kann nicht als SSRF-Werkzeug missbraucht werden.

---

## 7. Datenflussdiagramme

### 7.1 Erstinbetriebnahme und Discovery

```mermaid
sequenceDiagram
    autonumber
    participant UI as React UI
    participant T as Tauri Core
    participant API as FastAPI
    participant UC as RunDiscovery
    participant D as Discovery-Adapter
    participant FB as FRITZ!Box
    participant KS as Credential Mgr
    participant DB as SQLite

    T->>API: spawn fmo-backend --port 0
    API-->>T: stdout: READY port=53127
    T-->>UI: {baseUrl, token}
    UI->>API: POST /discovery/scans
    API->>UC: Job starten
    API-->>UI: 202 {job_id}
    UC->>D: Interfaces ermitteln (psutil)
    par parallel
        D->>FB: SSDP M-SEARCH (urn:dslforum-org:device:InternetGatewayDevice:1)
        D->>FB: DNS fritz.box
        D->>FB: optional ARP-Sweep
    end
    D->>FB: GET :49000/tr64desc.xml
    FB-->>D: Modell, Firmware, UDN
    UC->>DB: Kandidaten speichern
    UC-->>UI: WS job.finished
    UI->>API: POST /networks (+ Benutzer/Passwort)
    API->>FB: TR-064 Login-Test (Digest)
    API->>KS: Passwort speichern
    API->>DB: mesh_network (credential_ref)
```

### 7.2 Periodische Messung → Score → Empfehlungen

```
 APScheduler (alle N Minuten)
        │
        ▼
 CollectMeasurements ──► CredentialStore (Keyring) ──► Passwort (nur im RAM)
        │
        ├─► Tr064MeshAdapter ──► Mesh-Liste (JSON) ──┐
        ├─► Tr064WifiAdapter ──► Radios, Clients     ├──► TopologyBuilder (Domain)
        ├─► NeighborScanPort ──► Nachbar-APs         │          │
        └─► DeviceInfoPort   ──► Firmware, Uptime ───┘          ▼
                                                     TopologySnapshot + Measurements
                                                                │
                                                                ▼
                                                     Repositories ──► SQLite
                                                                │
                                                                ▼
                                       ComputeHealthScore (HealthScorer, Domain)
                                                                │
                                                                ▼
                                      GenerateRecommendations (Regelwerk, Domain)
                                                                │
                                                                ▼
                                    EventBus ──► WebSocket ──► UI aktualisiert Dashboard
```

### 7.3 Berichtserstellung

```
UI ─POST /reports─► GenerateReport ─► Repos (Score, Snapshots, Zeitreihen, Empfehlungen)
                         │
                         ▼
                 ReportViewModel (Domain-DTO, anonymisiert optional)
                         │
                         ▼
                 ReportLabRenderer ─► %LOCALAPPDATA%\…\reports\<id>.pdf ─► report-Tabelle
                         │
                         ▼
                 WS job.finished ─► UI ─GET /reports/{id}/file─► Download/Öffnen
```

---

## 8. Ordnerstruktur

```
fritz-mesh-optimizer/
├── README.md                        Projektüberblick, Schnellstart, Lizenz
├── .editorconfig                    Einheitliche Einrückung/Zeilenenden (CRLF-sicher)
├── .gitignore
├── .gitattributes                   Zeilenenden-Regeln (wichtig für Windows-Entwickler)
├── Makefile                         Einheitliche Kommandos (lint, test, build) – Windows: via `just`
├── justfile                         Plattformunabhängige Task-Definitionen
│
├── docs/
│   ├── 01-systemplanung.md          Dieses Dokument
│   ├── 02-health-score.md           Formeln, Gewichte, Beispielrechnungen (Phase 5)
│   ├── 03-tr064-mapping.md          Welche TR-064-Aktion liefert welche Kennzahl
│   ├── adr/                         Ausführliche Architecture Decision Records (ADR-001 …)
│   ├── diagrams/                    Mermaid-/PlantUML-Quellen
│   └── user-guide/                  Endnutzer-Doku (Onboarding, FRITZ!Box-Benutzer anlegen)
│
├── backend/
│   ├── pyproject.toml               Abhängigkeiten, Ruff, mypy (strict), pytest, Entry-Points
│   ├── uv.lock                      Reproduzierbare Abhängigkeitsauflösung
│   ├── alembic.ini                  Migrations-Konfiguration
│   ├── fmo-backend.spec             PyInstaller-Spezifikation für das Sidecar-Binary
│   ├── migrations/
│   │   ├── env.py                   Alembic-Umgebung (nutzt App-Konfiguration)
│   │   └── versions/                Versionierte Schemamigrationen
│   ├── src/fmo/
│   │   ├── __init__.py              Paketversion
│   │   ├── main.py                  CLI-Einstieg, Uvicorn-Start, Port-Handshake
│   │   ├── core/
│   │   │   ├── config.py            Settings (pydantic-settings), Pfadauflösung
│   │   │   ├── logging.py           Logging-Setup, Redaction-Filter, Rotation
│   │   │   ├── errors.py            Fehlerhierarchie
│   │   │   └── clock.py             Abstraktion der Zeit (testbar)
│   │   ├── domain/
│   │   │   ├── models/              Entitäten & Value Objects (dataclasses, frozen)
│   │   │   │   ├── device.py        Device, DeviceType, MeshRole, MacAddress
│   │   │   │   ├── topology.py      MeshNode, MeshLink, Topology, NodeKind, Medium
│   │   │   │   ├── wifi.py          Radio, WifiBand, Channel, NeighborAp
│   │   │   │   ├── measurement.py   Measurement, MetricName
│   │   │   │   └── health.py        HealthScore, ScoreComponent, Grade
│   │   │   ├── topology/
│   │   │   │   ├── builder.py       Rohdaten → Topology-Graph
│   │   │   │   └── classifier.py    Rollenklassifikation (Master/Repeater/Powerline …)
│   │   │   ├── scoring/
│   │   │   │   ├── scorer.py        HealthScorer (Gewichtung, Aggregation)
│   │   │   │   ├── weights.py       Versionierte Gewichtssätze
│   │   │   │   └── components/      signal.py, channel.py, stability.py, load.py,
│   │   │   │                        roaming.py, interference.py
│   │   │   ├── recommendations/
│   │   │   │   ├── engine.py        Führt Regeln aus, priorisiert
│   │   │   │   └── rules/           Einzelregeln (eine Datei je Regel)
│   │   │   └── placement/
│   │   │       └── advisor.py       Repeater-Standortheuristik
│   │   ├── application/
│   │   │   ├── ports/               Protocols für alle Adapter & Repositories
│   │   │   ├── use_cases/           Ein Modul je Use Case
│   │   │   ├── jobs.py              Job-Registry
│   │   │   └── events.py            In-Process-Event-Bus
│   │   ├── infrastructure/
│   │   │   ├── discovery/           ssdp.py, dns_probe.py, tr064_probe.py, arp.py, interfaces.py
│   │   │   ├── fritz/               connection.py, device_info.py, mesh.py, wifi.py, webui_channels.py
│   │   │   ├── wlan_local/          netsh.py (Windows-WLAN-Scan + Parser)
│   │   │   ├── smarthome/           pyfritzhome_adapter.py (optional)
│   │   │   ├── persistence/         database.py, orm.py, repositories/
│   │   │   ├── security/            keyring_store.py, tokens.py, tls_pinning.py
│   │   │   ├── reporting/           reportlab_renderer.py, templates/
│   │   │   └── scheduling/          scheduler.py
│   │   └── api/
│   │       ├── app.py               App-Factory, Lifespan, Middleware
│   │       ├── container.py         Dependency-Injection-Verdrahtung
│   │       ├── security.py          Token-Prüfung, Host-Header-Prüfung
│   │       ├── errors.py            Exception → Problem Details
│   │       ├── schemas/             Pydantic-Request/Response-Modelle
│   │       └── routers/             health.py, discovery.py, networks.py, topology.py,
│   │                                wifi.py, measurements.py, health_scores.py,
│   │                                recommendations.py, reports.py, settings.py, ws.py
│   └── tests/
│       ├── conftest.py              Fixtures (In-Memory-DB, Fake-Adapter, TestClient)
│       ├── fixtures/                Aufgezeichnete TR-064-/Mesh-Listen-Antworten (anonymisiert)
│       ├── unit/                    Domain & Use Cases (ohne I/O)
│       ├── integration/             Repositories, API, Adapter gegen Fixtures
│       └── contract/                Prüft Fake-Adapter gegen gleiche Port-Spezifikation
│
├── frontend/
│   ├── package.json                 Skripte, Abhängigkeiten
│   ├── vite.config.ts               Build + Vitest-Konfiguration
│   ├── tsconfig.json                strict: true
│   ├── tailwind.config.ts           Designsystem (Farben für Score-Stufen)
│   ├── index.html
│   ├── src/
│   │   ├── main.tsx                 Bootstrap, QueryClient, Router
│   │   ├── App.tsx                  Layout, Navigation
│   │   ├── api/                     client.ts, generated/ (aus OpenAPI), ws.ts
│   │   ├── features/                discovery/, topology/, health/, wifi/,
│   │   │                            recommendations/, history/, reports/, settings/
│   │   ├── shared/                  components/, hooks/, lib/ (Formatierung, i18n)
│   │   └── styles/                  index.css (Tailwind-Layer)
│   └── tests/                       Vitest + Testing Library (Komponenten), MSW-Mocks
│
├── desktop/
│   └── src-tauri/
│       ├── Cargo.toml               Rust-Abhängigkeiten (tauri 2, tauri-plugin-shell)
│       ├── tauri.conf.json          Fenster, CSP, externalBin, Installer
│       ├── capabilities/            Tauri-2-Berechtigungen (minimal)
│       ├── binaries/                fmo-backend-x86_64-pc-windows-msvc.exe (Build-Artefakt)
│       ├── icons/
│       └── src/                     main.rs, sidecar.rs, commands.rs
│
├── docker/
│   ├── backend.Dockerfile           Multi-Stage, non-root, für CI/Headless-Linux
│   ├── frontend.Dockerfile          Build + nginx (Dev/Demo)
│   └── docker-compose.yml           Dev-Stack; Backend mit network_mode: host (Linux)
│
├── scripts/
│   ├── build-sidecar.ps1            PyInstaller-Build + Kopie nach desktop/src-tauri/binaries
│   ├── build-release.ps1            Gesamt-Build Windows-Installer
│   ├── gen-api-client.ps1 / .sh     OpenAPI → TypeScript
│   └── record-fixture.py            Zeichnet echte TR-064-Antworten auf und anonymisiert sie
│
├── tests/
│   └── e2e/                         Playwright-Tests gegen Backend mit Fake-Adaptern
│
└── .github/
    └── workflows/
        ├── ci.yml                   Lint, Typecheck, Tests (Linux + Windows), import-linter
        └── release.yml              Windows-Installer bauen und signieren
```

**Bewusste Abweichung vom Beispiel:** Es gibt keinen Top-Level-Ordner `database/`. Schema und Migrationen gehören zum Backend (`backend/migrations`), weil sie mit dem ORM-Code zusammen versioniert werden müssen. Die Laufzeit-Datenbank liegt nicht im Repository, sondern unter `%LOCALAPPDATA%\FritzMeshOptimizer\data\fmo.sqlite3`. Unit- und Integrationstests liegen bei der jeweiligen Komponente; der Top-Level-Ordner `tests/` enthält nur komponentenübergreifende E2E-Tests.

---

## 9. Entwicklungs-Roadmap

| Phase | Inhalt | Ergebnis / Abnahmekriterium | Aufwand (PT) |
|---|---|---|---|
| **1** | Systemplanung | Dieses Dokument | 2 |
| **2** | Backend-Grundgerüst: Config, Logging, DB, Alembic, Health-Endpunkt, ORM-Modelle (Device, MeshNetwork, Measurement …), Tests, CI | `pytest` grün, `GET /api/v1/health` liefert 200, `alembic upgrade head` erzeugt Schema | 4 |
| **3** | Discovery: psutil-Interfaces, SSDP, DNS-Probe, TR-064-Probe, optional ARP; Geräteinfo via fritzconnection; Credential Store | FRITZ!Box im Testnetz gefunden; Modell/Firmware/IP/MAC/Rolle sichtbar; Unit-Tests mit Fixtures | 5 |
| **4** | Mesh-Topologie: Mesh-Liste parsen, Klassifikation (Master, Mesh-Repeater, Router, Repeater, Powerline), Links mit Raten; Snapshots | `GET /topology` liefert konsistenten Graph; Fallback ohne Mesh-Liste über Hosts-Tabelle | 5 |
| **5** | Health-Score: 6 Teil-Scorer, Gewichte, Begründungen; Dokument `02-health-score.md` | Deterministische Scores für Fixture-Szenarien („gut“, „Repeater zu weit weg“, „Kanal überfüllt“) | 4 |
| **6** | Frontend MVP: Discovery-Flow, Dashboard, Topologie-Graph, Score-Ansicht | Bedienbarer Ablauf im Browser gegen lokales Backend; Vitest grün | 7 |
| **7** | Historie: Scheduler, Messreihen, Verdichtung, Trenddiagramme | 7-Tage-Lauf ohne Fehler, Daten verdichtet | 4 |
| **8** | Empfehlungen + Standortberatung | ≥ 10 Regeln, jede mit Unit-Test | 5 |
| **9** | PDF-Berichte | Bericht mit Topologie, Score, Trends, Maßnahmen, optional anonymisiert | 3 |
| **10** | Tauri-Integration: Sidecar, Token-Handshake, Installer | MSI/NSIS-Installer startet App auf sauberem Windows 11 ohne Python | 4 |
| **11** | Härtung & Release: E2E-Tests, Security-Review, Performance, Doku | Release Candidate 1.0 | 4 |
| **später** | Smart-Home-Inventar, geführte Kanalwechsel (schreibend, mit Bestätigung), Grundriss-Editor, Mehrsprachigkeit (EN) | | – |

**Meilensteine:** M1 „Backend sieht das Netz“ (nach Phase 4) · M2 „Netz wird bewertet“ (Phase 5) · M3 „Bedienbare App“ (Phase 6–7) · M4 „Release 1.0“ (Phase 11).

---

## 10. Vorschau Health-Score (Detaillierung in Phase 5)

Gesamtscore = gewichtete Summe der Teil-Scores (je 0–100), Gewichte konfigurierbar und versioniert:

| Kategorie | Gewicht v1 | Hauptkennzahlen |
|---|---|---|
| Signalqualität | 25 % | Client-Signal (dBm), Link-Rate / Max-Rate der Backhaul-Links |
| Mesh-Stabilität | 20 % | Knoten-Verfügbarkeit, Link-Wechsel, Backhaul-Medium (LAN > 5 GHz > 2,4 GHz) |
| Kanalbelegung | 15 % | Anzahl/Stärke fremder APs auf gleichem/überlappendem Kanal |
| Interferenzen | 15 % | Überlappende 2,4-GHz-Kanäle (nicht 1/6/11), DFS-Ereignisse, Kanalbreite vs. Umgebung |
| Auslastung | 15 % | Clients je Radio, Verhältnis aktuelle/maximale Rate, WAN-Auslastung |
| Roaming | 10 % | „Sticky Clients“ (schwaches Signal trotz besserem Knoten), Band-Steering-Erfolg |

Notenschema: A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, F < 40. Fehlen Daten für eine Kategorie, wird sie aus der Gewichtung herausgenommen und renormiert (statt pauschal 0 Punkte); das UI zeigt die Datenabdeckung an.

---

## 11. Technologie-Stack (final)

| Bereich | Technologie | Version (Ziel) |
|---|---|---|
| Laufzeit | Python | 3.12 |
| Web | FastAPI, Uvicorn, Pydantic v2, pydantic-settings | aktuell stabil |
| Persistenz | SQLAlchemy 2.0, Alembic, SQLite (WAL) | |
| FRITZ!-Zugriff | fritzconnection ≥ 1.13, pyfritzhome (optional) | |
| Netzwerk | psutil, scapy (optional, Npcap), asyncio-UDP für SSDP, httpx | |
| Sicherheit | keyring (Windows Credential Manager) | |
| Scheduling | APScheduler 3.x | |
| PDF | ReportLab | |
| Qualität | Ruff, mypy (strict), import-linter, pytest, pytest-asyncio, pytest-cov, pip-audit | |
| Frontend | React 18, TypeScript 5 (strict), Vite, TailwindCSS, Recharts, @xyflow/react, TanStack Query, React Router | |
| Frontend-Tests | Vitest, Testing Library, MSW | |
| Desktop | Tauri 2.x (Rust stable), WebView2 | |
| Packaging | PyInstaller (Sidecar), Tauri Bundler (NSIS/MSI) | |
| Container | Docker, docker compose | |
| CI | GitHub Actions (ubuntu + windows Matrix) | |
