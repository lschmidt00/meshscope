# Verlauf und automatische Messung (Phase 7)

![Signal der Repeater-Anbindungen im Verlauf](images/verlauf-hell.png)

## Ablauf eines Messlaufs

```
MonitoringService (alle N Minuten)          „Jetzt analysieren“ im Dashboard
            │                                          │
            └──────────────┬───────────────────────────┘
                           ▼
        GenerateRecommendations(refresh_topology=True)
          1. Topologie per TR-064 lesen → Snapshot
          2. Health-Score (Stabilität mit Strukturwechseln der letzten 24 h)
          3. Empfehlungen abgleichen
          4. Messwerte speichern (85 Werte je Lauf im Referenznetz)
```

* Gemessen werden alle Netzwerke mit hinterlegten Zugangsdaten, nacheinander.
* Läufe überlappen nie; ein manueller Lauf während eines laufenden wird mit `409` abgelehnt.
* Fehler eines Netzwerks (z. B. FRITZ!Box nicht erreichbar) erscheinen im Status und im
  Dashboard, ohne den Dienst oder andere Netzwerke zu beeinträchtigen.
* Der erste Lauf startet 30 Sekunden nach dem Programmstart (konfigurierbar).

**Entscheidung:** eigener `asyncio`-Dienst statt APScheduler (Abweichung von Planung A-7) – nur
zwei periodische Aufgaben ohne Kalenderlogik; eine Abhängigkeit weniger; direkt testbar.

## Messwerte

| Bezug | `subject_key` | Metriken |
|---|---|---|
| Netzwerk | `network` | Health-Score, sechs Teilbewertungen, WLAN-Geräte, Geräte online |
| Repeater-Anbindung | `<MAC oben>><MAC unten>/<Band>` | Signal (dBm), Rate Empfang/Senden (Mbit/s), Anteil der Maximalrate (%), Verfügbarkeit (%) |
| Funkmodul | `<MAC>/<Band>` | Kanalauslastung (%), Rauschpegel (dBm), Kanal, Geräte |
| Endgerät | `<MAC>` | Signal (dBm) |

Schlüssel beruhen auf MAC-Adressen und bleiben daher über Neustarts der Geräte stabil. Die
API liefert zu jedem Subjekt einen Anzeigenamen (z. B. „FRITZ!Repeater 2400 · 5 GHz“).

## Aufbewahrung

| Daten | Regel | Standard |
|---|---|---|
| Rohwerte | danach zu Stundenmitteln verdichtet | 7 Tage |
| Stundenmittel | danach gelöscht | 365 Tage |
| Topologie-Snapshots | vollständig; danach nur erster Snapshot des Tages und jeder Strukturwechsel | 2 Tage |
| Health-Scores | vollständig; danach der letzte je Stunde; nach 365 Tagen gelöscht | 7 Tage |

Die Aufbewahrung läuft alle 6 Stunden automatisch (oder per `POST /monitoring/retention`).
Größenordnung bei 15-Minuten-Intervall und dem Referenznetz: ca. 57 000 Rohwerte (7 Tage) und
ca. 745 000 Stundenwerte pro Jahr – für SQLite unkritisch.

## Konfiguration

| Variable | Standard | Bedeutung |
|---|---|---|
| `FMO_MONITORING_ENABLED` | `true` | automatische Messung an/aus |
| `FMO_MONITORING_INTERVAL_MINUTES` | `15` | Intervall (1–1440) |
| `FMO_MONITORING_INITIAL_DELAY_S` | `30` | Wartezeit bis zum ersten Lauf |
| `FMO_RETENTION_RAW_DAYS` | `7` | Aufbewahrung der Rohwerte |
| `FMO_RETENTION_HOURLY_DAYS` | `365` | Aufbewahrung der Stundenmittel |
| `FMO_RETENTION_SNAPSHOT_FULL_DAYS` | `2` | vollständige Snapshot-Historie |

## Schnittstellen

| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/api/v1/networks/{id}/measurements?metric=…&from=…&to=…&subject_key=…` | Zeitreihen (je Subjekt eine Serie, Roh- und Stundenwerte gemeinsam; Standard: 24 h) |
| GET | `/api/v1/networks/{id}/measurements/catalog?days=30` | verfügbare Metriken mit Anzeigenamen und Subjekten |
| GET | `/api/v1/monitoring/status` | Intervall, letzter/nächster Lauf, Ergebnis je Netzwerk |
| POST | `/api/v1/monitoring/run` | Messlauf sofort ausführen |
| POST | `/api/v1/monitoring/retention` | Aufbewahrung sofort anwenden |

## Oberfläche

* **Messwerte im Verlauf:** Metrik wählen, Zeitraum 24 Stunden / 7 Tage / 30 Tage; je Gerät
  bzw. Verbindung eine Linie in fester Farbe (folgt dem Gerät, nicht der Reihenfolge);
  Legende in Textfarbe, Fadenkreuz-Tooltip mit allen Werten, bis vier Serien zusätzlich
  direkt beschriftet; bei mehr als acht Serien (z. B. Endgeräte) Auswahl eines Geräts.
* **Tabellenansicht** mit aktuellem Wert, Minimum und Maximum je Serie (barrierearme
  Alternative; einige helle Linienfarben liegen unter 3:1 Kontrast).
* **Statusanzeige** im Kopf des Dashboards: Intervall, letzter und nächster Lauf, Fehler.
* Die acht Linienfarben wurden mit dem Palettenvalidator geprüft (Nachbarpaare, hell und dunkel).
