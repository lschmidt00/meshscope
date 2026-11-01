# Frontend (Phase 6)

![Dashboard](images/dashboard-hell.png)

## Funktionsumfang

| Bereich | Inhalt |
|---|---|
| **Einrichtung** | Netzwerkscan als Hintergrund-Job mit Fortschritt → Gerät wählen → Zugangsdaten → Netzwerk anlegen. Manuelle IP-Eingabe möglich. Fehler der FRITZ!Box (z. B. falsches Passwort) werden verständlich angezeigt. |
| **Dashboard** | Ein Klick „Jetzt analysieren“: Topologie lesen, Health-Score und Empfehlungen berechnen. |
| **Health-Score** | Gesamtwert als Kennzahl mit Note und Datenabdeckung; sechs Teilbewertungen mit Erklärung, Gewicht und Abdeckung im Tooltip; Verlauf ab der zweiten Analyse. |
| **Empfehlungen** | Nach Priorität und geschätztem Nutzen sortiert, Schritte aufklappbar, „Erledigt“ / „Verwerfen“ wird gespeichert. |
| **Mesh-Topologie** | Interaktiver Graph: Master oben, Repeater darunter; je Repeater eine Zeile pro Band mit Rate, Signal und Qualitätsstufe; zusätzliche Bänder gestrichelt; Klick auf eine Verbindung zeigt alle Details; Endgeräte ein-/ausblendbar. |
| **Standortberatung** | Je Repeater Urteil, Bandtabelle (Signal, Ratenquote, AVM-Bewertung) und Begründung. |
| **Geräte** | AVM-Inventar mit Modell, Typ, Mesh-Rolle, FRITZ!OS, IP, MAC. |

## Architektur

```
main.tsx ─► QueryClientProvider ─► ApiProvider(client) ─► App
                                                           ├─ SetupWizard
                                                           └─ Dashboard ─► features/*
api/connection.ts ── Tauri: invoke("get_backend_connection") │ Browser: Vite-Proxy + VITE_FMO_API_TOKEN
api/client.ts ────── fetch + Bearer-Token, RFC-9457 → ApiError
api/schema.d.ts ──── aus dem OpenAPI-Schema des Backends generiert
```

| Entscheidung | Begründung |
|---|---|
| **TanStack Query** statt globalem Store (ADR-009) | Fast der gesamte Zustand ist Server-Zustand; Cache, Neuladen und Invalidierung nach „Analysieren“ ohne eigenen Code. |
| **Generierte API-Typen** (`openapi-typescript`) | Frontend und Backend können nicht unbemerkt auseinanderlaufen: Der Backend-Test `test_openapi_up_to_date` schlägt fehl, wenn `scripts/gen-api-client.sh` nach einer API-Änderung nicht ausgeführt wurde. Der Abgleich deckte bereits zwei fehlende Felder auf (`availability_pct`, `supports_5ghz`). |
| **Kein Router** | Eine Seite je Netzwerk; Navigation über Zustand genügt und spart eine Abhängigkeit. |
| **React Flow und Recharts nachgeladen** | Start-Bundle 283 kB statt 807 kB; Graph und Verlaufsdiagramm laden bei Bedarf. |
| **Reine Funktionen für Layout und Graph-Elemente** | `layoutTopology` und `buildFlowElements` sind ohne Browser testbar. |
| **Verbindungsdaten in den Knotenkarten** statt als Kantenbeschriftung | Mehrband-Backhaul erzeugt parallele Kanten; Beschriftungen überlagerten sich (im Screenshot-Test sichtbar geworden). |
| **TypeScript 5.9** statt 7.0 | `openapi-typescript` setzt TypeScript 5 voraus. |
| **React-Flow-Hinweis bleibt sichtbar** | MIT-Lizenz, aber die Entwickler bitten, ihn nur mit Pro-Abo auszublenden. |

## Farben und Barrierefreiheit

Die Farbrollen sind in `src/styles/index.css` als CSS-Variablen definiert, mit eigenen Stufen für
den dunklen Modus (folgt der Windows-Einstellung).

| Rolle | Hell | Dunkel | Verwendung |
|---|---|---|---|
| Serie 1 (Blau) | `#2a78d6` | `#3987e5` | Mesh Master, Balken, Verlaufslinie |
| Serie 2 (Orange) | `#eb6834` | `#d95926` | Mesh Repeater |
| Serie 3 (Aqua) | `#1baf7a` | `#199e70` | Powerline |
| Status gut / mäßig / schwach / kritisch | `#0ca30c` / `#fab219` / `#ec835a` / `#d03b3b` | gleich | Verbindungsqualität, Prioritäten |

* Die drei Kategoriefarben wurden mit einem Palettenvalidator geprüft (alle Paare, hell und
  dunkel): Helligkeitsband, Sättigung, Unterscheidbarkeit bei Farbfehlsichtigkeit (ΔE ≥ 9,2) und
  normalem Sehen (ΔE ≥ 20,9) bestanden. Aqua liegt im hellen Modus unter 3:1 Kontrast – daher
  trägt jeder Knoten zusätzlich ein Textlabel.
* **Statusfarben stehen nie allein**: immer mit Symbol (● ▲ ◆ ✖) und Text.
* Teilbewertungen sind direkt beschriftet; der Tooltip ist auch per Tastatur (Fokus) erreichbar.
* Formulare mit Labels, Fehler als `role="alert"`, Fortschritt als `<progress>`.

![Mesh-Graph im dunklen Modus](images/topologie-dunkel.png)

## Tests

* **Vitest + Testing Library** (53 Tests): Formatierung, Qualitätsstufen, Baum-Layout, API-Client
  inkl. Fehlerbehandlung und Verbindungsauflösung, Graph-Elemente, alle Feature-Komponenten und die
  App-Abläufe (Einrichtung, Analyse, Statusänderung, Fehlerfälle).
* Eine **Fake-API** beantwortet Anfragen anhand von Routen; die Fixtures stammen aus dem echten
  Backend mit dem anonymisierten realen Netz (`src/test/fixtures`).
* Zusätzlich wurde der komplette Ablauf im Browser (Chromium) gegen das echte Backend geprüft:
  Einrichtung, Analyse, Dashboard hell/dunkel – ohne Konsolenfehler im Produktions-Build.

## Grenzen

* Die Desktop-Integration (Tauri, Token-Handshake) folgt in Phase 10; bis dahin läuft die
  Oberfläche im Browser mit Token aus `.env.development.local`.
* Ohne Verlaufsdaten (Phase 7) zeigt der Verlauf erst ab der zweiten manuellen Analyse etwas.
