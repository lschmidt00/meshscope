# Sicherheit / Security

## Sicherheitslücken melden

Bitte melde Sicherheitslücken **nicht** als öffentliches Issue, sondern vertraulich über
GitHub: *Security → Report a vulnerability* in diesem Repository (Private Vulnerability
Reporting). Du bekommst in der Regel innerhalb von 7 Tagen eine Rückmeldung.

Please do **not** open public issues for security problems. Report them privately via
*Security → Report a vulnerability* on this repository.

## Unterstützte Versionen

Sicherheitskorrekturen gibt es nur für die jeweils neueste veröffentlichte Version.

## Sicherheitskonzept in Kürze

- **Nur lesend:** Die App ruft auf der FRITZ!Box ausschließlich lesende TR-064-Aktionen auf und
  ändert keine Einstellungen.
- **Lokal:** Keine Cloud, keine Telemetrie. Die Daten liegen in einer lokalen SQLite-Datenbank.
- **Zugangsdaten:** Das FRITZ!Box-Passwort wird in der Anmeldeinformationsverwaltung des
  Betriebssystems gespeichert (über `keyring`), nicht in der App-Datenbank.
- **Lokale API:** Das Backend lauscht nur auf `127.0.0.1` und verlangt ein API-Token
  (mindestens 32 Zeichen).
- **Verbindung zur FRITZ!Box:** TR-064 nutzt HTTP-Digest-Authentifizierung; das Passwort selbst
  wird nicht übertragen. Bei aktiviertem TLS prüft `fritzconnection` das selbstsignierte
  Zertifikat der FRITZ!Box nicht. Zertifikats-Pinning (Trust on First Use) ist geplant.
- **Testdaten:** Echte Geräteexporte werden vor dem Einchecken anonymisiert
  (siehe `backend/tests/fixtures/README.md`).

Empfehlung: Lege für die App einen eigenen FRITZ!Box-Benutzer an, der nur die nötige
Berechtigung hat.
