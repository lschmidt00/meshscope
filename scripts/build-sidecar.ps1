# Baut das Backend als Einzeldatei (PyInstaller) und legt es so ab, wie Tauri es als Sidecar
# erwartet: desktop\src-tauri\binaries\fmo-backend-<Ziel-Triple>.exe
#
# Voraussetzungen: uv, Rust (für das Ziel-Triple via `rustc -vV`).
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")

$triple = $env:TARGET_TRIPLE
if (-not $triple) {
    $triple = (rustc -vV | Select-String "^host: (.+)$").Matches[0].Groups[1].Value
}
if (-not $triple) { throw "Ziel-Triple konnte nicht ermittelt werden (rustc installiert?)." }

Push-Location (Join-Path $root "backend")
try {
    uv sync --locked --extra packaging
    if ($LASTEXITCODE -ne 0) { throw "uv sync fehlgeschlagen" }
    uv run --no-sync pyinstaller packaging/fmo-backend.spec --noconfirm --clean `
        --distpath build/sidecar/dist --workpath build/sidecar/work
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller fehlgeschlagen" }

    $binaries = Join-Path $root "desktop\src-tauri\binaries"
    New-Item -ItemType Directory -Force -Path $binaries | Out-Null
    $target = Join-Path $binaries "fmo-backend-$triple.exe"
    Copy-Item "build\sidecar\dist\fmo-backend.exe" $target -Force
    Write-Host "Sidecar erstellt: $target"
}
finally {
    Pop-Location
}
