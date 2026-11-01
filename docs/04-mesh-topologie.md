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
| `signal_dbm` | Signalstärke am Zielknoten in dBm (Fallback: am Quellknoten) |
| `placement_hint` | AVM-Standortbewertung des Repeater-Uplinks: `ok`, `too_far`, `too_close` |
| `is_uplink` | gewählte Anbindung des Zielknotens |
| `is_backhaul` | Verbindung zwischen zwei AVM-Geräten |

**Uplinks:** Elternknoten ist der Nachbar auf dem kürzesten Weg zum Master. Alle Verbindungen
zu ihm sind Uplinks (`is_uplink`); der **primäre** (`uplink_uid`) wird gewählt nach
LAN > Powerline > WLAN, dann höchster aktueller Rate, dann Maximalrate, dann Band.
Clients leiten nie weiter.

## AVM-Format: verifiziert an einem realen Export

Grundlage: FRITZ!Box 6690 Cable, FRITZ!OS 8.25, Mesh-Liste `schema_version` 8.7, mit
FRITZ!Repeater 2400, FRITZ!Box 7490 und FRITZ!WLAN Repeater 1750E (Fixture
`backend/tests/fixtures/meshlist_real_6690_fos825.json`, anonymisiert).

| Annahme | Ergebnis |
|---|---|
| Datenraten in kbit/s | ✅ bestätigt |
| `rx`/`tx` aus Sicht von `node_1` | ✅ bestätigt – die FRITZ!Box meldet ihre Messung als `rx_*`, wenn sie `node_1` ist, sonst als `tx_*` |
| Signal als RCPI | ❌ korrigiert: `rx_rcpi`/`tx_rcpi` sind **dBm**, gemessen an `node_1` bzw. `node_2`; `255` = fehlt |
| Getrennte Verbindungen über `state` | ✅ Feld vorhanden (`CONNECTED`) |
| Ein Uplink je Repeater | ❌ korrigiert: Repeater nutzen **2,4 und 5 GHz gleichzeitig** – alle Verbindungen zum Elternknoten sind Uplinks |

Zusätzlich genutzte Felder:

| Feld | Verwendung |
|---|---|
| `node_interfaces[].client_position` (`ok`/`too_far`/`too_close`) | AVMs eigene **Standortbewertung** je Repeater-Uplink → `placement_hint` (Grundlage für Standortempfehlungen) |
| `ip_addresses` (mit Präfix und Attributen) | IP der Knoten; bevorzugt `MANAGEMENT`, ohne Link-Local und Gastnetz. Host-Tabelle nur noch als Fallback |
| `opmode`, `current_channel`, `current_channel_info.channel_width`, `channel_utilization` | Schnittstellendetails für Kanal- und Auslastungsbewertung (Phase 5) |

Beispiel aus dem realen Netz:

```
FRITZ!Box 6690 Cable  [Mesh Master]  FW 8.25  8 Client(s)
└─ FRITZ!Repeater 2400  [Mesh Repeater]  FW 8.25  2 Client(s)
      ↳ WLAN 5GHz · ↓ 292/1733 ↑ 390/1733 Mbit/s · 20% der Maximalrate · -79 dBm · AVM: zu weit entfernt  (primär)
      ↳ WLAN 2.4GHz · ↓ 260/288 ↑ 288/288 Mbit/s · 95% der Maximalrate · -60 dBm · AVM: Standort ok
```

## Datenschutz beim Export

`--export-mesh` ersetzt MAC-Adressen (Herstellerteil bleibt), **alle IP-Adressen inkl.
Präfixschreibweise** (IPv6-Adressen enthalten das öffentliche Präfix des Anschlusses und bei
EUI-64 die echte MAC), Gerätenamen, LLDP-Namen, DHCP-Herstellerkennungen und SSIDs.

## Struktur-Hash

`structure_hash` umfasst AVM-Geräte, ihren Typ, Elternknoten und die Menge aller Uplinks
(Medium/Band; nicht der primäre, der mit den Raten wechseln kann) –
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
