# Test-Fixtures

Synthetische, im Aufbau den Originalen nachempfundene Antworten von FRITZ!-Geräten.
Alle MAC-Adressen, Seriennummern und UDNs sind erfunden. Echte Aufzeichnungen müssen vor dem
Einchecken anonymisiert werden (Werkzeug folgt: `scripts/record-fixture.py`).

| Datei | Inhalt |
|---|---|
| `tr64desc_fritzbox_7590ax.xml` | `tr64desc.xml` einer FRITZ!Box (FRITZ!OS 7.57) |
| `tr64desc_repeater_6000.xml` | `tr64desc.xml` eines FRITZ!Repeaters |
| `tr64desc_foreign.xml` | Beschreibung eines Nicht-AVM-Geräts (muss verworfen werden) |
| `meshlist.json` | Mesh-Liste: Master, WLAN-Repeater, Powerline, FRITZ!Box als Repeater, Clients |
| `meshlist_topology.json` | Mesh-Liste mit Verbindungen, nachempfunden einem realen Netz (6690 Cable als Master, Repeater 2400 per 5 GHz, 7490 per LAN, 1750E per 2,4 GHz hinter dem 2400, Powerline-Paar), inkl. doppelter, getrennter und verwaister Verbindungen |
