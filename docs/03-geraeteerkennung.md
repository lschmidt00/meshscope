# Geräteerkennung und TR-064-Zugriff (Phase 3)

## Überblick

```
                       ohne Zugangsdaten                          mit Zugangsdaten
┌────────────────────────────────────────────────────────┐   ┌──────────────────────────────┐
│ 1. Schnittstellen (psutil, nur private IPv4, keine VMs)  │   │ TR-064 (fritzconnection)      │
│ 2. parallel: SSDP M-SEARCH  +  DNS "fritz.box"           │   │  DeviceInfo1:GetInfo          │
│ 3. Fallback: TCP-Probe Port 49000 im eigenen Subnetz     │   │  LANEthernetInterfaceConfig1  │
│ 4. tr64desc.xml je Kandidat → nur AVM-Geräte             │──▶│  Hosts1:X_AVM-DE_GetMeshList… │
│    Modell, Firmware, MAC (UDN/ARP-Cache)                 │   │  Hosts1:GetSpecificHostEntry  │
└────────────────────────────────────────────────────────┘   └──────────────────────────────┘
                 DiscoverDevices (async Job)                     InspectDevice / RegisterNetwork
```

## Woher kommt welche Information?

| Feld | Ohne Anmeldung | Mit Anmeldung (TR-064) |
|---|---|---|
| Modell | `tr64desc.xml` → `device/modelName` | `DeviceInfo1:GetInfo` → `NewModelName` |
| Firmware | `systemVersion/Minor.Patch` (z. B. `7.57`) | `NewSoftwareVersion` (`256.07.57` → normalisiert `7.57`) |
| IP-Adresse | Absender der SSDP-Antwort / DNS / Port-Probe | angesprochene Adresse; Mesh-Knoten über `Hosts1:GetSpecificHostEntry` |
| MAC-Adresse | letzte 12 Hex-Zeichen der AVM-UDN, sonst ARP-Cache | `LANEthernetInterfaceConfig1:GetInfo` → `NewMACAddress`, sonst Seriennummer |
| Mesh-Rolle | – (unbekannt) | Mesh-Liste: `mesh_role` (`master`/`slave`) + `is_meshed` |
| Gerätetyp | aus Modellname (Router/Repeater/Powerline) | ebenso |

Abbildung der Mesh-Rolle:

| Mesh-Liste | `is_meshed` | Ergebnis |
|---|---|---|
| `master` | beliebig | `master` |
| `slave` | `true` | `repeater` (auch eine FRITZ!Box im Repeater-Betrieb) |
| beliebig | `false` | `none` |
| sonst | `true` | `unknown` |

## Sicherheitsmaßnahmen

* **Nur lesende TR-064-Aktionen** – Allowlist im Adapter (`_READ_ONLY_ACTIONS`).
* **Nur lokale Ziele** – `parse_lan_address` lässt nur RFC-1918, ULA und Link-Local zu (Schutz gegen SSRF).
* **Nicht vertrauenswürdige Gerätedaten** – `tr64desc.xml` wird mit `defusedxml` geparst, max. 512 KiB, ohne Proxy (`trust_env=False`) und ohne Weiterleitungen.
* **Zugangsdaten** – nur im Credential Store des Betriebssystems (`keyring`); in der Datenbank steht nur der Schlüsselname `network:<Master-MAC>`. API-Fehler geben Eingabewerte nie zurück.
* **TLS** – `fritzconnection` prüft das Box-Zertifikat nicht (`verify=False`). Standard ist daher HTTP auf Port 49000; die Anmeldung ist durch HTTP-Digest geschützt (Passwort wird nie übertragen). Zertifikats-Pinning (TOFU, Feld `tls_fingerprint`) ist vorbereitet und folgt.
* **Logging** – der Logger von `fritzconnection` ist auf CRITICAL begrenzt (er kann im Debug-Modus SOAP-Inhalte protokollieren).

## Hinweise für Windows

* Beim ersten Scan fragt die **Windows-Firewall** ggf., ob `fmo-backend.exe` im privaten Netz kommunizieren darf. Wird das abgelehnt, kommen SSDP-Antworten nicht an. DNS und Port-Probe funktionieren trotzdem; der Scan meldet dann nur die per Fallback gefundenen Geräte.
* SSDP wird pro Netzwerkadapter einzeln gesendet (gebundener Socket + `IP_MULTICAST_IF`), damit VPN-Adapter die Suche nicht auf die falsche Schnittstelle umleiten.
* Virtuelle Adapter (Hyper-V/WSL, VirtualBox, VMware, Docker, VPNs) werden übersprungen.

## Benutzer auf der FRITZ!Box

Empfohlen ist ein eigener Benutzer (z. B. `fmo`) mit der Berechtigung **„FRITZ!Box Einstellungen“** – diese ist für TR-064 erforderlich. Ohne Benutzernamen verwendet fritzconnection ab FRITZ!OS 7.24 den zuletzt angemeldeten Benutzer.

## Ausprobieren ohne Frontend

```bash
fmo-discover                                   # Scan ohne Anmeldung
fmo-discover --probe always                    # zusätzlich TCP-Scan
fmo-discover --ip 192.168.178.1 --user fmo     # Gerät + Mesh auslesen (Passwortabfrage)
fmo-discover --json
```
