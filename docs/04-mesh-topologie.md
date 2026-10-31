# Mesh-Topologie (Phase 4)

## Ablauf

```
TR-064 (fritzconnection)                    Domäne (rein, testbar)                 Persistenz
┌───────────────────────────────┐  Mesh-   ┌──────────────────────────────┐      ┌───────────────────┐
│ Hosts1:X_AVM-DE_GetMeshListPath│  Beob-  │ 1. Bereinigen (Duplikate,     │      │ topology_snapshot │
│   → Knoten, Schnittstellen,     │ achtung │    getrennte/verwaiste Links) │ Topo │ snapshot_node     │
│     Verbindungen                │────────▶│ 2. Klassifizieren             │─────▶│ mesh_link         │
│ Hosts1:X_AVM-DE_GetHostListPath │         │ 3. Wurzel = Mesh Master       │ logie│ + Geräteinventar  │
│   → IP je MAC                   │         │ 4. Breitensuche → Uplinks/Hops│      └───────────────────┘
└───────────────────────────────┘         │ 5. Richtung + Raten ausrichten│
                                           └──────────────────────────────┘
```

## Knotentypen

| Typ (`kind`) | Regel (erste zutreffende gewinnt) | Beispiel |
|---|---|---|
| `mesh_master` | Mesh-Rolle `master` | FRITZ!Box 6690 Cable |
| `client` | kein AVM-Gerät | Laptop, Fernseher |
| `powerline` | Modell enthält „Powerline“ (im Mesh oder nicht) | FRITZ!Powerline 1260E |
| `mesh_repeater` | im Mesh, Rolle Repeater (`slave`) | FRITZ!Repeater 2400, **FRITZ!Box 7490 als Repeater** |
| `avm_router` | FRITZ!Box außerhalb des Mesh | FRITZ!Box als IP-Client ohne Mesh |
| `repeater` | AVM-Repeater außerhalb des Mesh | FRITZ!WLAN Repeater 310 ohne Mesh |

`device_type` (Router/Repeater/Powerline) bleibt zusätzlich erhalten. Eine FRITZ!Box im
Repeater-Betrieb ist also `kind = mesh_repeater`, `device_type = router`.

## Verbindungen

| Feld | Bedeutung |
|---|---|
| `source_uid` → `target_uid` | vom master-näheren zum master-ferneren Knoten |
| `medium` | `lan`, `wlan`, `plc` (Powerline), `unknown` |
| `band` | `2.4GHz`, `5GHz`, `6GHz` (nur WLAN) – aus Schnittstellenname (`AP:5G:0`) oder Kanal |
| `rate_rx_mbps` / `rate_tx_mbps` | aktuelle Rate aus Sicht des Zielknotens: rx = Empfang (Downlink), tx = Senden (Uplink) |
| `max_rate_*` | maximal ausgehandelte Rate |
| `rate_ratio` | aktuelle/maximale Rate (0…1), Mittel beider Richtungen |
| `signal_dbm` | Signalstärke (aus RCPI: `dBm = RCPI/2 − 110`) |
| `is_uplink` | gewählte Anbindung des Zielknotens |
| `is_backhaul` | Verbindung zwischen zwei AVM-Geräten |

**Uplink-Wahl** bei mehreren Möglichkeiten: kürzester Weg zum Master; bei Gleichstand
LAN > Powerline > WLAN 6 GHz > 5 GHz > 2,4 GHz, dann höhere Maximalrate. Clients leiten nie weiter.

## Annahmen zum AVM-Format (noch mit echtem Export zu verifizieren)

1. Datenraten (`cur_data_rate_*`, `max_data_rate_*`) in **kbit/s**.
2. `rx`/`tx` gelten aus Sicht von `node_1` der Verbindung.
3. Signalstärke als **RCPI** in `rx_rcpi` (255 = nicht verfügbar); negative Werte werden als dBm gelesen.
4. Getrennte Verbindungen haben `state != "CONNECTED"`.

Prüfung: `fmo-discover --ip <IP> --user <Benutzer> --export-mesh mesh.json` erzeugt einen
anonymisierten Export (MACs mit erhaltenem Herstellerteil, IPs, Namen und SSIDs ersetzt), der
als Test-Fixture dient. Werte lassen sich mit der Mesh-Übersicht der FRITZ!Box-Oberfläche
vergleichen.

## Struktur-Hash

`structure_hash` umfasst AVM-Geräte, ihren Typ, Elternknoten, Medium und Band der Uplinks –
**nicht** Datenraten und Clients. Er ändert sich also nur bei echten Topologieänderungen
(z. B. Repeater fällt von 5 GHz auf 2,4 GHz zurück) und dient ab Phase 7 dazu, Snapshots nur
bei Änderungen zu speichern.

## Schnittstellen

| Methode | Pfad | Beschreibung |
|---|---|---|
| POST | `/api/v1/networks/{id}/topology/refresh` | Topologie lesen, Inventar aktualisieren, Snapshot speichern (`201`) |
| GET | `/api/v1/networks/{id}/topology` | aktuelle Topologie (`?include_clients=false` = nur Infrastruktur) |
| GET | `/api/v1/networks/{id}/topology/snapshots` | Historie (`limit`, `offset`) |
| GET | `/api/v1/networks/{id}/topology/snapshots/{sid}` | historischer Snapshot |

CLI: `fmo-discover --ip <IP> --user <Benutzer> --topology [--clients] [--json]`

## Entscheidungen

| Entscheidung | Begründung |
|---|---|
| Refresh **synchron** statt als Job | Dauert wenige Sekunden; ein Job wird mit dem Scheduler (Phase 7) ergänzt. |
| Clients im Snapshot enthalten | Grundlage für Signal-/Roaming-Bewertung in Phase 5; per Parameter ausblendbar. |
| Snapshot bei jedem Refresh | Explizite Aktion des Nutzers; Deduplizierung über den Struktur-Hash folgt mit der periodischen Erfassung. |
| Knoten speichern `parent_uid`/`hops` | Abgeleitet, aber spart Neuberechnung beim Lesen historischer Snapshots. |
