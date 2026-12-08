# MeshScope for FRITZ!Box

A local desktop app for analyzing, scoring and optimizing FRITZ!Box mesh networks:
no cloud, no telemetry. *Deutsch: [README.md](README.md)*

> **Status:** Phases 1–10 done (discovery, topology, health score, UI, history, recommendations,
> PDF reports, desktop app with Windows installer). Open: hardening and release (11).
> The user interface is currently German only.

![Dashboard](docs/images/dashboard-hell.png)

## What it does

- Finds FRITZ!Box routers, repeaters and powerline adapters on your network
- Maps the mesh topology, including the band and quality of every link
- Computes a health score from signal quality, mesh stability, channel usage, interference,
  load and roaming
- Gives concrete recommendations (e.g. move a repeater closer, switch devices to 5 GHz,
  update FRITZ!OS) and placement advice
- Records history and exports PDF reports

## Components

| Folder | Contents |
|---|---|
| [`backend/`](backend/) | Python 3.12 · FastAPI · SQLAlchemy · SQLite · fritzconnection |
| [`frontend/`](frontend/) | React · TypeScript · Tailwind · React Flow · Recharts |
| [`desktop/`](desktop/) | Tauri 2 (Windows shell, runs the backend as a sidecar) |
| [`docs/`](docs/) | Architecture, decisions, formulas (German) |

## Quick start (backend)

```bash
cd backend
uv sync --extra dev
uv run pytest
uv run fmo-backend --port 8000
uv run fmo-discover                                         # find FRITZ! devices on your network
uv run fmo-discover --ip 192.168.178.1 --report report.pdf  # PDF report of the current state
```

## UI (development)

```bash
cd backend && FMO_API_TOKEN=<at least 32 characters> uv run fmo-backend --port 8000
```
```bash
cd frontend && echo "VITE_FMO_API_TOKEN=<same token>" > .env.development.local && npm install && npm run dev
```

Then open <http://localhost:5173>.

## Desktop app and Windows installer

```powershell
.\scripts\build-release.ps1      # Windows: sidecar + frontend + installer (NSIS/MSI)
```

Or on GitHub under *Actions → Desktop-Installer → Run workflow*. Details (German):
[docs/10-desktop-app.md](docs/10-desktop-app.md).

## Security and privacy

- Read-only: the app only calls read actions via TR-064 and never changes router settings.
- Everything stays local. The router password is stored in the operating system's credential
  store, not in the app database. The local API binds to `127.0.0.1` and requires a token.
- With TLS enabled, the FRITZ!Box's self-signed certificate is not verified; login is still
  protected by HTTP digest authentication. Certificate pinning is planned.

Report vulnerabilities privately: [SECURITY.md](SECURITY.md) · Contributing:
[CONTRIBUTING.md](CONTRIBUTING.md)

## Code signing policy

Windows installers are to be signed via SignPath Foundation once the project has been
accepted. Details, team roles and privacy policy: [Code signing policy](CODE_SIGNING_POLICY.md).

## License and trademarks

[MIT](LICENSE). FRITZ! and FRITZ!Box are trademarks of AVM GmbH. This is an independent
community project and is not affiliated with, endorsed or reviewed by AVM.
