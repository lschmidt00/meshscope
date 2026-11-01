# Optimierungsempfehlungen und Standortberatung (Phase 8)

Code: `backend/src/fmo/domain/placement/` und `backend/src/fmo/domain/recommendations/`

## 1. Ablauf

```
Topologie-Snapshot ──► Health-Score (Phase 5) ──► Standortberatung ──► 17 Regeln ──► Abgleich mit
                                                  (je Repeater)        (je Befund)   gespeichertem Stand
                                                                            │
                                     Simulation: Maßnahme umgesetzt? ──► neuer Score − alter Score
                                                                         = erwarteter Nutzen (Punkte)
```

## 2. Standortberatung

Je Repeater und Band:

1. **AVM-Bewertung** (`client_position`: ok / zu weit / zu nah) hat Vorrang.
2. Ohne AVM-Bewertung: **Signal am Repeater** – unter −67 dBm → näher heran, über −50 dBm → weiter weg.

Entscheidung je Repeater:

| Ergebnis | Bedingung |
|---|---|
| `wired` | bereits per LAN/Powerline angebunden – Standort frei wählbar |
| `use_wired` | ein Band „zu weit“ **und** auch das beste Band unter −75 dBm – ein neuer Standort hilft kaum |
| `move_closer` | mindestens ein Band „zu weit“ |
| `move_away` | alle Bänder „zu nah“ bzw. stärker als −50 dBm |
| `keep` | sonst (z. B. 5 GHz ok, 2,4 GHz „zu nah“: das schnellere Band hat Vorrang) |

**Entfernungsschätzung** (Log-Distanz-Modell für Innenräume, Exponent n = 3):

```
Faktor = d_neu / d_alt = 10 ^ ((Signal_ist − Signal_ziel) / 30)
```

Ziel beim Heranrücken: −67 dBm; beim Wegrücken: −62 dBm.
Beispiel: −79 dBm → Faktor 0,40 („auf etwa 40 % der heutigen Entfernung“).
Da kein Grundriss vorliegt, sind alle Empfehlungen **relativ** zum übergeordneten Gerät; Wände
und Decken verändern das reale Verhalten deutlich.

## 3. Regeln

| ID | Regel | Auslöser | Grundpriorität | Nutzen simuliert durch |
|---|---|---|---|---|
| R01 | Repeater näher heranstellen | Standortberatung `move_closer` | mittel | Band „zu weit“ → −65 dBm, 70 % Ratenquote |
| R02 | Per LAN/Powerline anbinden | `use_wired` (hoch) oder Umzug auf < 35 % der Entfernung nötig (niedrig, als Alternative) | hoch / niedrig | Uplinks → LAN 1 Gbit/s |
| R03 | Repeater weiter weg stellen | `move_away` | niedrig | „zu nah“ entfällt |
| R04 | Repeater-Kette auflösen | Repeater mit ≥ 2 Hops | mittel | Hops = 1 |
| R05 | Gerät nicht im Mesh | Repeater ohne Verbindung zum Master | kritisch | – |
| R06 | Weniger belegten Kanal wählen | Kanalauslastung ≥ 50 % (je Band) | mittel | Auslastung → 20 % |
| R07 | 2,4 GHz auf 20 MHz | Kanalbreite > 20 MHz im 2,4-GHz-Band | mittel | Breite → 20 MHz |
| R08 | Störquellen beseitigen | Rauschpegel über −85 dBm | mittel | Rauschen → −95 dBm |
| R09 | Hinweis DFS-Kanal | 5 GHz auf Kanal 52–144 | Hinweis | – |
| R10 | Bandsteuerung | ≥ 2 5-GHz-fähige Geräte mit gutem Signal im 2,4-GHz-Band | mittel | Geräte → 5 GHz |
| R11 | Sticky Clients neu verbinden | Geräte unter −72 dBm bei ≥ 2 Access Points | niedrig | Signal → −65 dBm |
| R12 | Geräte gleichmäßiger verteilen | ≥ 75 % der Geräte an einem Access Point | niedrig | – |
| R13 | Überfülltes Funkmodul entlasten | ≥ 20 Geräte an einem Funkmodul | mittel | – |
| R14 | Abdeckungslücke schließen | ≥ 4 Geräte und ≥ 25 % unter −75 dBm | mittel | – |
| R15 | FRITZ!OS prüfen | Repeater mit älterer Hauptversion als der Master | niedrig | – |
| R16 | Unzuverlässige Anbindung | Verfügbarkeit des primären Uplinks < 90 % | mittel | – |
| R17 | Instabile Mesh-Struktur | ≥ 2 Strukturwechsel in 24 h | hoch | – |

**Priorität:** Die Grundpriorität steigt mit dem simulierten Nutzen – ab 2 Punkten mindestens
„mittel“, ab 5 Punkten mindestens „hoch“. Sortierung: Priorität, dann Nutzen.

**Menüpfade** in der FRITZ!Box-Oberfläche werden nur genannt, wo sie über Versionen stabil sind
(„WLAN > Funkkanal“, „System > Update“); sonst mit Hinweis auf abweichende Bezeichnungen.

## 4. Status über Neuberechnungen hinweg

Jede Empfehlung hat einen Fingerabdruck `Regel:Bezug` (Bezug = MAC des Geräts bzw. `-`).

| Situation bei Neuberechnung | Ergebnis |
|---|---|
| neue Empfehlung | `open` |
| tritt erneut auf, war `open` | bleibt `open`, Inhalt aktualisiert |
| tritt erneut auf, war `done` oder `resolved` | wieder `open` (Problem besteht weiter) |
| tritt erneut auf, war `dismissed` | bleibt `dismissed` (Nutzerentscheidung wird respektiert) |
| war `open`, tritt nicht mehr auf | `resolved` (automatisch geschlossen) |

Nutzer setzen den Status auf `open`, `done` oder `dismissed`; `resolved` vergibt nur das System.

## 5. Beispiel: reales Netz

FRITZ!Box 6690 Cable mit Repeater 2400, FRITZ!Box 7490 und Repeater 1750E (Health-Score 85,0):

| # | Priorität | Empfehlung | Nutzen |
|---|---|---|---:|
| 1 | mittel | 5-GHz-fähige Geräte ins 5-GHz-Band bringen (3 von 8) | +2,7 |
| 2 | mittel | Repeater 1750E per LAN-Kabel oder Powerline anbinden (Umzug auf 29 % nötig) | +2,4 |
| 3 | mittel | Repeater 2400 näher an die FRITZ!Box stellen (auf ca. 40 %) | +1,7 |
| 4 | mittel | Repeater 1750E näher an die FRITZ!Box stellen (Alternative zu 2.) | +1,7 |
| 5 | niedrig | Geräte mit schwachem Signal neu verbinden (3 Geräte) | +1,9 |
| 6–7 | niedrig | FRITZ!OS von 7490 (7.62) und 1750E (7.32) prüfen | – |
| 8 | Hinweis | 5 GHz nutzt DFS-Kanal 52 | – |

Standortberatung: 2400 und 1750E **näher heran**, 7490 **beibehalten** (5 GHz gut angebunden;
für 2,4 GHz stünde er nah, das schnellere Band hat Vorrang).

## 6. Schnittstellen

| Methode | Pfad | Beschreibung |
|---|---|---|
| POST | `/api/v1/networks/{id}/recommendations/refresh` | neu berechnen (`refresh_topology`, `include_closed`) |
| GET | `/api/v1/networks/{id}/recommendations` | Liste (`status` mehrfach, Standard `open`) |
| PATCH | `/api/v1/networks/{id}/recommendations/{rid}` | Status setzen (`open`/`done`/`dismissed`) |
| GET | `/api/v1/networks/{id}/placement` | Standortberatung zum neuesten Snapshot |

CLI: `fmo-discover --ip <IP> --user <Benutzer> --recommendations [--json]`

## 7. Grenzen

* Keine Grundrisse: Standortempfehlungen sind relativ und als Richtwert zu verstehen.
* Der Nutzen ist eine Simulation mit typischen Werten nach der Maßnahme, keine Garantie.
* Ob neuere Firmware verfügbar ist, kann ohne Internetzugriff nicht geprüft werden (R15 ist ein
  Hinweis zum Prüfen).
* „Sticky Clients“ sind aus einer Momentaufnahme nur als Verdacht erkennbar.
