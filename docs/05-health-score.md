# Health-Score (Phase 5)

Der Health-Score bewertet ein FRITZ!-Mesh auf einer Skala von **0 bis 100 Punkten**. Er setzt
sich aus sechs Teilbewertungen zusammen, die jeweils ebenfalls 0–100 Punkte ergeben, eine
Begründung liefern und konkrete **Befunde** (Findings) erzeugen. Diese Befunde sind ab Phase 8
die Grundlage der Optimierungsempfehlungen.

Algorithmus-Version: **1.0.0** · Gewichtssatz: **v1** · Code: `backend/src/fmo/domain/scoring/`

## 1. Grundprinzipien

| Prinzip | Umsetzung |
|---|---|
| **Nachvollziehbar** | Jede Teilbewertung ist eine reine Funktion ohne Ein-/Ausgabe; Formeln stehen hier und im Docstring des Codes. Gespeicherte Scores enthalten Algorithmus-Version und Gewichte. |
| **Stetig statt sprunghaft** | Messwerte werden über eine lineare Rampe auf Punkte abgebildet (siehe 2.), nicht über harte Schwellen – kleine Änderungen bewirken kleine Score-Änderungen. |
| **Ehrlich bei fehlenden Daten** | Fehlen für eine Kategorie alle Daten, erhält sie **keinen** Wert (statt 0 oder 100) und wird aus der Gewichtung genommen. Die **Datenabdeckung** wird separat ausgewiesen. |
| **AVM-Wissen nutzen** | Die FRITZ!Box bewertet die Standorte ihrer Repeater selbst (`client_position`); diese Einschätzung fließt direkt ein. |

## 2. Rampenfunktion

```
ramp(Wert, Null-Punkt, Voll-Punkt) =  0                         wenn Wert jenseits Null-Punkt
                                      100                       wenn Wert jenseits Voll-Punkt
                                      100 · (Wert − Null) / (Voll − Null)   dazwischen
```

Beispiel Signal: `ramp(−72,5 dBm, −85, −60) = 50 Punkte`. Die Richtung ergibt sich aus der
Reihenfolge: `ramp(Auslastung, 70, 20)` belohnt niedrige Werte.

## 3. Gewichtung

| Kategorie | Gewicht | Begründung |
|---|---:|---|
| Signalqualität | **25 %** | Wichtigster Faktor für Geschwindigkeit und Abbrüche – betrifft jedes Gerät. |
| Mesh-Stabilität | **20 %** | Fällt eine Repeater-Anbindung aus, verlieren alle dort angebundenen Geräte den Zugang. |
| Kanalbelegung | **15 %** | Ein überfüllter Kanal bremst alle Geräte auf diesem Band gleichermaßen. |
| Interferenzen | **15 %** | Rauschen und ungünstige Kanalbreiten verringern den Signal-Rausch-Abstand aller Geräte. |
| Auslastung | **15 %** | Viele Geräte an einem Funkmodul teilen sich die Sendezeit. |
| Roaming | **10 %** | Betrifft vor allem mobile Geräte; Auswirkung meist lokal und zeitweise. |

**Gesamtwert**

```
Gesamt = Σ (Gewicht_i · Score_i) / Σ Gewicht_i     über alle Kategorien mit Score
Datenabdeckung = Σ (Gewicht_i · Abdeckung_i)       über alle Kategorien
```

**Noten:** A ≥ 90 · B ≥ 75 · C ≥ 60 · D ≥ 40 · F < 40

Die Gewichte sind als `ScoringWeights` konfigurierbar (Summe muss 1 ergeben).

## 4. Teilbewertungen

### 4.1 Signalqualität (25 %)

```
Backhaul-Verbindung WLAN       = Mittel( ramp(Signal, −85 → 0, −60 → 100 dBm),
                                         ramp(Ratenquote, 0,2 → 0, 0,8 → 100) )
Backhaul-Verbindung LAN        = 100
Backhaul-Verbindung Powerline  = ramp(aktuelle Rate, 50 → 0, 400 → 100 Mbit/s)
Repeater-Wert                  = bester seiner Uplinks
Client-Wert                    = ramp(Signal, −80 → 0, −55 → 100 dBm)

Score = 0,6 · Mittel(Repeater-Werte) + 0,4 · Mittel(Client-Werte)
```

* **Signalschwellen** nach gängiger WLAN-Praxis: −60 dBm sehr gut, −67 dBm ausreichend für
  Video/Telefonie, −70 dBm noch gut nutzbar, unter −80 dBm instabil.
* **Ratenquote** = aktuelle / maximal mögliche PHY-Rate (Mittel aus beiden Richtungen). Sie
  zeigt, wie viel der technisch möglichen Geschwindigkeit die Verbindung tatsächlich erreicht.
* **Bester Uplink:** FRITZ!-Repeater nutzen 2,4 und 5 GHz gleichzeitig; trägt ein Band gut,
  ist das Gerät gut angebunden. Ein schwaches Zusatzband wird als Befund gemeldet und in der
  Stabilität berücksichtigt.
* **Backhaul 60 %:** Eine schlechte Repeater-Anbindung bremst alle Geräte am Repeater.

Befunde: `backhaul_weak_signal` (Uplink unter −75 dBm), `clients_weak_signal`.

### 4.2 Mesh-Stabilität (20 %)

Je Repeater, ausgehend von 100 Punkten:

| Bedingung | Abzug |
|---|---:|
| nicht mit dem Master verbunden | Wert = 0 |
| keine stabile Anbindung (alle WLAN-Uplinks „zu weit“ oder unter −80 dBm, kein Kabel) | 40 |
| nur ein stabiler WLAN-Uplink (keine Reserve) | 10 |
| je Band mit AVM-Bewertung „zu weit entfernt“ | 15 |
| AVM-Bewertung „zu nah“ (Fläche verschenkt) | 5 |
| je Repeater zwischen Gerät und Master (Kette) | 10 (max. 30) |
| Verfügbarkeit des primären Uplinks unter 95 % | 95 − Verfügbarkeit (max. 25) |

```
Score = Mittel(Repeater-Werte) − 10 je Strukturwechsel in 24 h (max. 40)
```

* Ohne Repeater: 100 (keine Mesh-Verbindung, die ausfallen kann).
* **Strukturwechsel** werden über den Struktur-Hash der Topologie-Snapshots der letzten 24 Stunden
  gezählt (z. B. Repeater verliert die 5-GHz-Anbindung). Ohne Verlauf beträgt die Datenabdeckung 80 %.
* **Ketten** halbieren bei WLAN-Backhaul jeweils die verfügbare Bandbreite.

Befunde: `node_unreachable` (kritisch), `no_stable_uplink`, `repeater_too_far`,
`repeater_too_close`, `repeater_chain`, `low_availability`, `topology_changes`.

### 4.3 Kanalbelegung (15 %)

```
Funkmodul-Wert = ramp(Kanalauslastung %, 70 → 0, 20 → 100)
Score          = Mittel über alle Access-Point-Funkmodule
```

Die Kanalauslastung (`channel_utilization`) misst die FRITZ!Box selbst; sie umfasst auch die
Belegung durch Nachbarnetze. Bis 20 % gilt ein Kanal als frei, ab 70 % als überlastet.
Befund: `channel_busy` (≥ 50 %).

*Ausbaustufe:* Eine eigene Analyse der Nachbarnetze (Anzahl, Signalstärke je Kanal) folgt mit
dem Kanalscan.

### 4.4 Interferenzen (15 %)

Je Access-Point-Funkmodul:

```
Basis  = ramp(Rauschpegel, −80 → 0, −95 → 100 dBm)        (unbekannt: 100)
Abzug  25  bei 2,4 GHz mit mehr als 20 MHz Kanalbreite
Abzug   5  bei DFS-Kanal im 5-GHz-Band (Kanal 52–144)
Score  = Mittel über alle Access-Point-Funkmodule
```

* Ein **Rauschpegel** von −95 dBm und darunter ist ungestört; oberhalb von −80 dBm deuten Werte
  auf Störquellen hin (Mikrowelle, Funkkameras, Bluetooth, dichte Nachbarschaft).
* **40 MHz im 2,4-GHz-Band** belegen zwei Drittel des gesamten Bandes und überlappen fast
  zwangsläufig mit Nachbarnetzen.
* **DFS-Kanäle** sind nutzbar, müssen bei erkanntem Radar aber kurzzeitig gewechselt werden.

Befunde: `high_noise` (über −85 dBm), `wide_channel_24ghz`, `dfs_channel`.

### 4.5 Auslastung (15 %)

```
Funkmodul-Wert = ramp(verbundene WLAN-Geräte, 30 → 0, 10 → 100)
Verteilung     = ramp(größter Anteil eines Access Points, 0,9 → 0, 0,5 → 100)
                 (nur bei mindestens 2 Access Points und 6 WLAN-Geräten)
Score          = 0,6 · Mittel(Funkmodule) + 0,4 · Verteilung
```

Die FRITZ!Box liefert PHY-Raten, aber keinen echten Datendurchsatz je Verbindung; daher wird
die Auslastung über die Geräteanzahl und ihre Verteilung bewertet.
Befunde: `radio_crowded` (≥ 20 Geräte), `clients_unbalanced` (≥ 75 % an einem Access Point).

### 4.6 Roaming (10 %)

```
Haftende Geräte = Anteil der WLAN-Geräte mit Signal unter −72 dBm
                  Wert = ramp(Anteil, 0,4 → 0, 0,05 → 100)
Bandsteuerung   = Anteil der 5-GHz-fähigen Geräte, die trotz gutem Signal (≥ −65 dBm)
                  im 2,4-GHz-Band hängen
                  Wert = ramp(Anteil, 0,6 → 0, 0,1 → 100)
Score           = Mittel der verfügbaren Teilwerte
```

* **5-GHz-Fähigkeit** wird aus den gemeldeten WLAN-Standards abgeleitet (802.11a/ac = ja,
  nur b/g/n = nein, nur „ax“ = unbekannt) oder aus einer bestehenden 5-GHz-Verbindung.
* Weit entfernte Geräte sind im 2,4-GHz-Band richtig aufgehoben (größere Reichweite) und
  zählen deshalb nicht als Fehlsteuerung.
* „Haftende Geräte“ (Sticky Clients) sind aus einer Momentaufnahme nur als Verdacht erkennbar.

Befunde: `sticky_clients`, `band_steering` (Anteil > 30 %).

## 5. Beispielrechnung: reales Netz

FRITZ!Box 6690 Cable (Master, FRITZ!OS 8.25) mit FRITZ!Repeater 2400, FRITZ!Box 7490 und
FRITZ!WLAN Repeater 1750E, alle per WLAN (2,4 + 5 GHz) am Master; 14 aktive WLAN-Geräte.
Grundlage: `backend/tests/fixtures/meshlist_real_6690_fos825.json` (Regressionstest).

**Signalqualität – 83,0**

| Repeater | 2,4 GHz | 5 GHz | Wert (bester) |
|---|---|---|---:|
| Repeater 2400 | −60 dBm, Quote 0,95 → 100 | −79 dBm, Quote 0,20 → 12 | 100 |
| FRITZ!Box 7490 | −53 dBm, Quote 1,00 → 100 | −64 dBm, Quote 0,68 → 81,6 | 100 |
| Repeater 1750E | −67 dBm, Quote 0,81 → 86 | −83 dBm, Quote 0,13 → 4 | 86 |

Backhaul = 95,33 · Clients (14 Geräte, −78 … −15 dBm) = 64,57 ·
Score = 0,6 · 95,33 + 0,4 · 64,57 = **83,0**

**Mesh-Stabilität – 81,3**

| Repeater | Abzüge | Wert |
|---|---|---:|
| Repeater 2400 | 5 GHz „zu weit“ (−15), nur 2,4 GHz stabil (−10) | 75 |
| FRITZ!Box 7490 | 2,4 GHz „zu nah“ (−5) | 95 |
| Repeater 1750E | 5 GHz „zu weit“ (−15), keine Reserve (−10), Verfügbarkeit 94 % (−1) | 74 |

Score = (75 + 95 + 74) / 3 = **81,3** (ohne Verlauf; Abdeckung 80 %)

**Kanalbelegung – 100:** alle acht Access-Point-Funkmodule zwischen 1 % und 17 % Auslastung.

**Interferenzen – 94,2:** Master mit −93 dBm Rauschen (2,4 GHz: 86,7; 5 GHz zusätzlich DFS-Kanal
52: 81,7), Repeater −102 … −107 dBm (100 bzw. 95 mit DFS) → Mittel **94,2**.

**Auslastung – 92,9:** höchstens 6 Geräte je Funkmodul (alle 100 Punkte); 57 % der Geräte am
Master → Verteilung 82,3 · Score = 0,6 · 100 + 0,4 · 82,3 = **92,9**.

**Roaming – 49,0:** 3 von 14 Geräten unter −72 dBm (21 % → 53,1); 3 von 8 5-GHz-fähigen Geräten
trotz gutem Signal im 2,4-GHz-Band (37,5 % → 45,0) → **49,0**.

**Gesamt**

```
0,25·83,03 + 0,20·81,33 + 0,15·100 + 0,15·94,17 + 0,15·92,9 + 0,10·49,03 = 85,0  →  Note B
```

Wichtigste Befunde: Repeater 2400 und 1750E stehen laut FRITZ!Box für 5 GHz zu weit vom Master
entfernt (ihre 5-GHz-Anbindung erreicht nur 13–20 % der möglichen Rate); drei 5-GHz-fähige Geräte
nutzen trotz gutem Signal 2,4 GHz.

## 6. Schnittstellen

| Methode | Pfad | Beschreibung |
|---|---|---|
| POST | `/api/v1/networks/{id}/health-scores` | Score berechnen (neuester Snapshot; `?refresh=true` liest vorher neu, `?snapshot_id=` für historische Snapshots) |
| GET | `/api/v1/networks/{id}/health-scores/latest` | letzter Score mit Teilbewertungen und Befunden |
| GET | `/api/v1/networks/{id}/health-scores` | Verlauf (`limit`, `offset`) |
| GET | `/api/v1/networks/{id}/health-scores/{sid}` | einzelner Score |

CLI: `fmo-discover --ip <IP> --user <Benutzer> --health [--json]`

## 7. Grenzen und Ausbaustufen

| Grenze | Geplante Lösung |
|---|---|
| Nachbarnetze werden nur indirekt (über die Kanalauslastung) erfasst. | Kanalscan über FRITZ!Box-Oberfläche bzw. Windows-WLAN-Scan. |
| Stabilität aus einer Momentaufnahme; Verlauf erst mit mehreren Snapshots. | Periodische Erfassung (Phase 7). |
| PHY-Raten statt echtem Datendurchsatz. | Verkehrszähler je Gerät, sofern FRITZ!OS sie liefert. |
| „Sticky Clients“ nur als Verdacht erkennbar. | Signalverlauf je Gerät über die Zeit (Phase 7). |
