# Baut den Windows-Installer (NSIS und MSI) der Desktop-App.
#
#   1. Backend als Sidecar (PyInstaller)
#   2. Frontend (Vite) – über beforeBuildCommand in tauri.conf.json
#   3. Tauri-Build mit Installern
#
# Voraussetzungen: uv, Node.js 22, Rust (MSVC), WebView2 (in Windows 10/11 enthalten).
# Ergebnis: desktop\src-tauri\target\release\bundle\{nsis,msi}\
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")

& (Join-Path $PSScriptRoot "build-sidecar.ps1")

Push-Location (Join-Path $root "frontend")
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci (frontend) fehlgeschlagen" }
}
finally { Pop-Location }

Push-Location (Join-Path $root "desktop")
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci (desktop) fehlgeschlagen" }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Tauri-Build fehlgeschlagen" }
}
finally { Pop-Location }

Get-ChildItem (Join-Path $root "desktop\src-tauri\target\release\bundle") -Recurse -Include *.exe, *.msi |
    ForEach-Object { Write-Host "Installer: $($_.FullName)" }
