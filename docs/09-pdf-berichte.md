# Phase 9 – PDF-Berichte

Ein Bericht fasst den Zustand eines Mesh-Netzwerks auf drei bis fünf A4-Seiten zusammen:
zum Ablegen, Ausdrucken oder Weitergeben (z. B. an einen IT-Dienstleister).

![Erste Seite eines Berichts](images/bericht-seite1.png)

## Inhalt

| Abschnitt | Quelle |
|---|---|
| Kopf: Netzwerkname, Zeitraum, Erstellungszeit | Netzwerk, Uhr |
| Health-Score mit Note und Kennzahlen (Geräte, Endgeräte online, offene Empfehlungen, Strukturwechsel, Datenabdeckung) | neuester Health-Score, Snapshots im Zeitraum |
| Teilbewertungen als Balken mit Statustext, Gewicht und Erklärung | Health-Score |
| Verlauf des Health-Scores mit Notengrenzen A/B, Durchschnitt, Minimum, Maximum, Veränderung | Messwerte `network.health_score` (roh und Stundenmittel); ohne Messwerte die gespeicherten Scores |
| Offene Empfehlungen, wichtigste zuerst, mit Maßnahmen und geschätztem Gewinn | Empfehlungen (Status `open`); Anzahl erledigter/verworfener als Fußnote |
| Standortberatung je Repeater mit Entfernungsfaktor | Standortberater (neuester Snapshot) |
| Mesh-Geräte: Rolle, Modell, FRITZ!OS, IP, MAC, Anbindung je Band, Anzahl Endgeräte | Topologie des bewerteten Snapshots |
| Befunde (Warnungen und kritische Befunde, höchstens 12) | Health-Score |
| Methodik: Gewichte, Notenskala, Datengrundlage, Version des Verfahrens | Health-Score |

Jede Seite trägt in der Fußzeile App-Version, Netzwerkname, Erstellungszeit und „Seite x von y“.

## Architektur

```text
fmo.domain.reporting          ReportInput → build_report() → ReportData  (rein, ohne I/O)
                              Anonymizer (Aliase, Textersetzung)
fmo.application.ports         ReportRendererPort, ReportFileStorePort, ReportRepositoryPort
fmo.application.use_cases     GenerateReport, ReportQueries
fmo.infrastructure.reporting  ReportLabPdfRenderer (pdf.py), LocalReportFileStore (files.py)
fmo.infrastructure.persistence  ReportRow (Tabelle report, Migration 0006)
```

* **Fachlich vs. Darstellung:** `build_report` trifft alle inhaltlichen Entscheidungen
  (Sortierung, Texte, Anonymisierung). Der Renderer setzt nur noch das fertige Modell um. Ein
  späterer HTML- oder DOCX-Export braucht nur einen weiteren `ReportRendererPort`.
* **Wiederverwendung in der CLI:** `fmo-discover --ip … --report bericht.pdf [--anonymize]`
  erzeugt denselben Bericht direkt aus einer Live-Messung, ohne Datenbank (Momentaufnahme
  ohne Verlauf).

## Entscheidungen

| Nr. | Frage | Entscheidung | Begründung |
|---|---|---|---|
| B-1 | Bibliothek | **ReportLab** (Planung A-5) | Reines Python, unter Windows ohne GTK/Cairo; lässt sich problemlos mit PyInstaller bündeln. |
| B-2 | Schrift | PDF-Standardschrift **Helvetica**, Zeichen außerhalb von WinAnsi werden ersetzt (`−`→`-`, `≥`→`>=`, `→`→`->`) | Keine Schriftdatei bündeln oder einbetten; deutsche Umlaute, „“ und – sind enthalten. |
| B-3 | Synchron statt Hintergrund-Job | `POST /reports` antwortet direkt mit `201` | Die Erzeugung dauert unter einer Sekunde (gemessen: ca. 0,1 s für das Referenznetz). Ein Job mit Polling wäre unnötige Komplexität. Abweichung von der Planung (Kapitel 5). |
| B-4 | Ablage | Datei im Berichtsverzeichnis (`%LOCALAPPDATA%\FritzMeshOptimizer\reports`), Datenbank speichert nur den **Dateinamen** samt SHA-256 und Größe | Portabel, wenn der Datenordner verschoben wird; die Prüfsumme deckt nachträgliche Änderungen auf (Warnung im Log). |
| B-5 | Sicherheit der Ablage | Nur einfache Dateinamen (`[A-Za-z0-9._-]`, kein `..`), atomares Schreiben | Ein manipulierter Datenbankeintrag kann keine Dateien außerhalb des Berichtsverzeichnisses lesen oder löschen. |
| B-6 | Verlauf ohne Lücken-Überbrückung | Die Linie wird an Messlücken unterbrochen (Lücke > 3 × Median-Abstand, mindestens 3 h) | Zeiten, in denen die App nicht lief, sollen nicht als stabil erscheinen. |
| B-7 | Zeitachse | Immer der gesamte Berichtszeitraum | Ehrliche Darstellung: wenig Messwerte erscheinen als kurzes Stück am Ende, nicht gestreckt. |
| B-8 | Löschen eines Netzwerks | Entfernt auch alle Berichtsdateien | Keine verwaisten Dateien mit Netzwerkdaten. |

## Anonymisierung

Sicherheitskonzept 6.1 („PDF enthält MACs/SSIDs“). Mit `anonymize: true`:

* MAC-Adressen entfallen (Gerätetabelle, Freitexte → `[MAC]`).
* IPv4-Adressen werden auf das Subnetz gekürzt (`192.168.178.x`), IPv6-Adressen entfallen.
* Vom Nutzer vergebene Namen werden ersetzt: AVM-Geräte durch ihr Modell (bei gleichen Modellen
  nummeriert, z. B. „FRITZ!Repeater 1200 (2)“), Endgeräte durch „Gerät 1“, „Gerät 2“, …
* Der Netzwerkname wird zu „Mesh-Netzwerk“.
* Alle Freitexte (Empfehlungen, Befunde, Erklärungen, Standortberatung) laufen durch dieselbe
  Ersetzung. Ersetzt werden nur ganze Wörter (keine Teiltreffer wie „Wohnzimmerlampe“) und nur
  Namen ab drei Zeichen.

SSIDs liest die App bisher nicht aus; sie können daher nicht im Bericht stehen.

## API

| Methode | Pfad | Ergebnis |
|---|---|---|
| POST | `/api/v1/networks/{id}/reports` | `{period_days: 1–365 (30), anonymize: false}` → `201` + `ReportRead`, `Location`-Header |
| GET | `/api/v1/networks/{id}/reports` | Liste, neueste zuerst |
| GET | `/api/v1/networks/{id}/reports/{rid}` | Metadaten (`download_name`, `file_sha256`, `size_bytes`, …) |
| GET | `/api/v1/networks/{id}/reports/{rid}/file` | `application/pdf`, `Content-Disposition: attachment; filename*=UTF-8''…`, `Cache-Control: no-store` |
| DELETE | `/api/v1/networks/{id}/reports/{rid}` | `204`, Datei wird mitgelöscht |

Fehler: `404` ohne Topologie bzw. für unbekannte Berichte oder fehlende Dateien, `422` bei
ungültigem Zeitraum.

## Oberfläche

Karte **PDF-Berichte** im Dashboard: Zeitraum (7/30/90 Tage), Option „Anonymisieren“, Knopf
„PDF-Bericht erstellen“ (lädt den Bericht sofort herunter) und die Liste vorhandener Berichte mit
„Herunterladen“ und „Löschen“. Der Download läuft mit dem Bearer-Token über `fetch` und eine
Blob-URL, da ein einfacher Link den Token nicht mitsenden könnte.

## Tests

* `tests/unit/test_reporting_builder.py` – Inhalte, Sortierung, Anonymisierung (keine MAC, IP
  oder Client-Namen in irgendeinem Text), Aliase, Statistik.
* `tests/unit/test_report_pdf.py` – gültiges PDF, alle Abschnitte, Seitenzählung, Zeichenersatz,
  Lückenerkennung, anonymisiertes PDF ohne MAC/IP, Dateiablage (Pfadangriffe, atomares Schreiben).
* `tests/integration/test_reports.py` – Use Case mit echter Datenbank, Verlauf aus Messwerten,
  Aufräumen bei Fehlern und beim Löschen eines Netzwerks, kompletter API-Ablauf, CLI.
* `frontend/src/features/reports/reports.test.tsx` – Erstellen mit Optionen, sofortiger
  Download mit Token, Löschen, Fehleranzeigen, Dateiname aus `Content-Disposition`.
