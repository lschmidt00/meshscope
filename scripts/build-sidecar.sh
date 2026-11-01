#!/usr/bin/env bash
# Baut das Backend als Einzeldatei (PyInstaller) und legt es so ab, wie Tauri es als Sidecar
# erwartet: desktop/src-tauri/binaries/fmo-backend-<Ziel-Triple>[.exe]
#
# Voraussetzungen: uv, Rust (für das Ziel-Triple via `rustc -vV`).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
triple="${TARGET_TRIPLE:-$(rustc -vV | sed -n 's/^host: //p')}"
if [[ -z "$triple" ]]; then
  echo "Ziel-Triple konnte nicht ermittelt werden (rustc installiert?)." >&2
  exit 1
fi
ext=""
[[ "$triple" == *windows* ]] && ext=".exe"

cd "$root/backend"
uv sync --locked --extra packaging
uv run --no-sync pyinstaller packaging/fmo-backend.spec --noconfirm --clean \
  --distpath build/sidecar/dist --workpath build/sidecar/work

target="$root/desktop/src-tauri/binaries/fmo-backend-$triple$ext"
mkdir -p "$(dirname "$target")"
cp "build/sidecar/dist/fmo-backend$ext" "$target"
chmod +x "$target"
echo "Sidecar erstellt: $target"
