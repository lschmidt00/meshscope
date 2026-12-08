# Phase 10 – Desktop-App (Tauri) und Windows-Installer

Die Desktop-App besteht aus drei Teilen, die zu einem Installer gebündelt werden:

```text
MeshScope.exe  (Tauri 2, Rust)
 ├── WebView2 zeigt frontend/dist (React)
 └── startet fmo-backend.exe (PyInstaller, Python 3.12) als Sidecar
         └── lauscht nur auf 127.0.0.1:<freier Port>, Daten in %LOCALAPPDATA%\MeshScope
```

## Start-Ablauf

```mermaid
sequenceDiagram
    participant Shell as Tauri-Shell (sidecar.rs)
    participant Backend as fmo-backend
    participant UI as Oberfläche (WebView)
    Shell->>Shell: Token erzeugen (32 Byte Zufall, hex)
    Shell->>Backend: start --port 0 --token-stdin --exit-with-parent
    Shell->>Backend: stdin: <Token>\n  (stdin bleibt offen)
    Backend->>Backend: Socket binden, Migrationen
    Backend-->>Shell: stdout: {"event":"ready","host":"127.0.0.1","port":53127}
    UI->>Shell: invoke("get_backend_connection")
    Shell-->>UI: {baseUrl: "http://127.0.0.1:53127", token}
    UI->>Backend: GET /api/v1/... (Authorization: Bearer <Token>)
```

* Der Token entsteht in der Shell und wird **nur über stdin** übergeben, nie als Argument oder
  Umgebungsvariable (beide sind für andere Prozesse des Benutzers sichtbar).
* `get_backend_connection` wartet, bis das Backend bereit ist (höchstens 90 s), und liefert
  sonst eine verständliche Fehlermeldung.
* stderr des Backends (JSON-Logs) wird laufend gelesen, damit die Pipe nie voll läuft; die
  letzte Zeile erscheint in der Fehlermeldung, falls der Start scheitert. Die vollständigen Logs
  schreibt das Backend ohnehin nach `%LOCALAPPDATA%\MeshScope\logs\fmo.log`.

## Beenden und Absturz

| Situation | Verhalten |
|---|---|
| App wird geschlossen | `RunEvent::Exit` beendet den Sidecar-Prozess. |
| App stürzt ab oder wird hart beendet | Die stdin-Pipe schließt sich; das Backend erkennt das (`--exit-with-parent`) und fährt **geordnet** herunter (Messung stoppen, Datenbank schließen). |
| Backend stürzt ab | Automatischer Neustart nach 1 s, 2 s, 4 s – höchstens **3-mal** pro Sitzung. Danach zeigt die Oberfläche die Ursache. |
| Neuer Port nach Neustart | Der API-Client erkennt den Netzwerkfehler, fragt die Verbindung einmal neu ab und wiederholt die Anfrage. |

`--exit-with-parent` ist unter Windows notwendig: PyInstaller-Einzeldatei-Programme bestehen
aus einem Startprozess und dem eigentlichen Python-Prozess. Beendet die Shell den Startprozess,
liefe der Python-Prozess sonst weiter. Er erbt aber die stdin-Pipe und bemerkt so das Ende.

Lokal geprüft (Linux, Xvfb): App startet Backend, Oberfläche lädt Daten, `kill -9` auf das
Backend führt zum Neustart, nach dem Beenden der App laufen keine Backend-Prozesse mehr.

## Sicherheit

| Maßnahme | Umsetzung |
|---|---|
| Minimale Rechte des WebViews | `capabilities/default.json`: nur `core:default`. Das Shell-Plugin nutzt ausschließlich die Rust-Seite; das Frontend kann keine Programme starten, keine Dateien lesen und keine beliebigen URLs abrufen. |
| CSP | `default-src 'self'`, `connect-src` nur `ipc:` und `http://127.0.0.1:*`, `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`. |
| Backend nur lokal | Bindet an `127.0.0.1`, prüft Host-Header (DNS-Rebinding) und CORS-Origin (`http://tauri.localhost`), verlangt den Bearer-Token. |
| Prototype Pollution | `freezePrototype: true`. |
| Kein Auto-Updater | Planung 3.3: keine Verbindung ins Internet. |
| Installation ohne Administratorrechte | NSIS `installMode: currentUser` (nach `%LOCALAPPDATA%\Programs`). |

## Entscheidungen

| Nr. | Frage | Entscheidung | Begründung |
|---|---|---|---|
| D-1 | PyInstaller Einzeldatei oder Ordner | **Einzeldatei** (`--onefile`) | Tauri bündelt Sidecars als einzelne Datei (`externalBin`). Nachteil: ca. 3 s Start, weil sich das Programm entpackt; das fällt beim App-Start kaum auf. Kandidat für Phase 11: Ordner-Variante als Ressource. |
| D-2 | Kein UPX | `upx=False` | UPX-gepackte Programme lösen häufig Fehlalarme von Virenscannern aus. |
| D-3 | Token-Format | 64 Hex-Zeichen aus `getrandom` | Keine zusätzliche Abhängigkeit, erfüllt die Mindestlänge des Backends (32). |
| D-4 | WebView2 | `embedBootstrapper` | Windows 10/11 bringen WebView2 meist mit; fehlt es, installiert der eingebettete Bootstrapper es nach. |
| D-5 | Installer-Formate | NSIS (empfohlen, ohne Admin) und MSI (für Verteilung in Firmen) | Beide aus demselben Build. |
| D-6 | Code-Signatur | noch keine | Ohne Zertifikat zeigt Windows SmartScreen beim ersten Start eine Warnung („Weitere Informationen → Trotzdem ausführen“). Signatur gehört zu Phase 11. |
| D-7 | Entwicklungs-Token im Frontend | `.env.development.local` statt `.env.local` | Vite liest `.env.local` auch beim Produktions-Build; ein Entwickler-Token landete sonst im Installer. |

## Bauen

### Windows-Installer (lokal)

Voraussetzungen: [uv](https://docs.astral.sh/uv/), Node.js 22,
[Rust](https://rustup.rs/) mit MSVC-Toolchain (Visual Studio Build Tools, „Desktopentwicklung
mit C++“).

```powershell
.\scripts\build-release.ps1
```

Ergebnis: `desktop\src-tauri\target\release\bundle\nsis\…_x64-setup.exe` (NSIS) und
`desktop\src-tauri\target\release\bundle\msi\*.msi` (je Sprache eine Datei).

### Über GitHub Actions

Workflow **Desktop-Installer** (`.github/workflows/desktop.yml`): manuell starten
(„Run workflow“) oder ein Tag `v*` pushen. Er baut den Sidecar, führt den Rauchtest
(`scripts/smoke_sidecar.py`) mit der echten `.exe` aus, baut App und Installer und lädt beide
als Artefakt hoch, zusammen mit `SHA256SUMS.txt`.

### Release veröffentlichen

1. Version in `desktop/src-tauri/tauri.conf.json` (und passend in `Cargo.toml`,
   `desktop/package.json`, `frontend/package.json`, `backend/pyproject.toml`) setzen und mergen.
2. Tag auf `main` setzen und pushen, z. B. `git tag v0.1.0 && git push origin v0.1.0`.
   Weicht der Tag von der Version in `tauri.conf.json` ab, bricht der Workflow ab.
3. Der Workflow erzeugt einen Herkunftsnachweis (GitHub Build Provenance) für die Installer
   und legt einen **Release-Entwurf** mit Installern und Prüfsummen an.
4. Entwurf unter *Releases* prüfen, Text ergänzen und von Hand veröffentlichen.

Die CI prüft bei jedem Push zusätzlich die Rust-Seite (Formatierung, Clippy, Unit-Tests).

### Einzelschritte

```bash
./scripts/build-sidecar.sh        # bzw. scripts\build-sidecar.ps1 unter Windows
python scripts/smoke_sidecar.py desktop/src-tauri/binaries/fmo-backend-<triple>[.exe]
cd desktop && npm ci && npm run build    # Installer
cd desktop && npm run dev                # Entwicklung: Vite-Server + App-Fenster
```

Für die Arbeit an Oberfläche oder Backend ist der Browser-Modus schneller (siehe
[README](../README.md)); `npm run dev` im Ordner `desktop/` braucht einen gebauten Sidecar und
erlaubt dem Debug-Backend zusätzlich die Origin `http://localhost:5173`.

## Tests

* Rust (`cargo test`): Auswertung der Startmeldung, Basis-URL (IPv4/IPv6), Token, Wartezeiten
  für Neustarts, Fehlermeldungen, Warten auf `Ready`/`Failed`/Timeout, JSON-Form der Verbindung.
* Backend: `--exit-with-parent` (Dateiende, defekte Pipe, Server stoppt).
* Frontend: Neuermittlung der Verbindung nach Netzwerkfehler (einmalig, nicht bei Abbruch),
  keine Zwischenspeicherung fehlgeschlagener Ermittlungen, Fehler der Shell als `ConnectionError`.
* `scripts/smoke_sidecar.py`: das gebündelte Programm von außen (lokal unter Linux und in der
  Windows-Pipeline).
