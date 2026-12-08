# Mitmachen / Contributing

Danke für dein Interesse! Issues und Pull Requests sind auf Deutsch oder Englisch willkommen.
Issues and pull requests are welcome in German or English.

## Fehler melden

Bitte gib an: FRITZ!Box-Modell und FRITZ!OS-Version, beteiligte Repeater, Betriebssystem und
App-Version, sowie die Schritte zum Nachstellen.

**Keine echten Netzwerkdaten posten:** Entferne vor dem Anhängen von Logs oder Exporten
MAC-Adressen, Gerätenamen, WLAN-Namen und Seriennummern. Sicherheitslücken bitte vertraulich
melden, siehe [SECURITY.md](SECURITY.md).

## Entwicklung

Voraussetzungen: Python 3.12 mit [uv](https://docs.astral.sh/uv/), Node.js 22, für die
Desktop-App zusätzlich Rust und Tauri 2. Schnellstart siehe [README.md](README.md).

Vor einem Pull Request bitte lokal ausführen (dasselbe prüft die CI):

```bash
cd backend
uv run ruff check src tests && uv run ruff format --check src tests
uv run mypy && uv run mypy tests
uv run lint-imports
uv run pytest
```

```bash
cd frontend
npm ci && npm run typecheck && npm test
```

## Regeln

- Ein Pull Request pro Thema, mit Tests für neues Verhalten.
- Commit-Nachrichten nach [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat(topology): …`, `fix(discovery): …`).
- Die App bleibt **nur lesend**: keine Änderungen an der FRITZ!Box-Konfiguration ohne vorherige
  Diskussion im Issue.
- Echte Gerätedaten für Test-Fixtures müssen anonymisiert sein
  (siehe `backend/tests/fixtures/README.md`).

Mit einem Beitrag erklärst du dich einverstanden, dass er unter der
[MIT-Lizenz](LICENSE) des Projekts veröffentlicht wird.
