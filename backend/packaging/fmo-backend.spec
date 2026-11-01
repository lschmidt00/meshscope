# PyInstaller-Spezifikation für das Backend als Einzeldatei (Tauri-Sidecar).
#
# Bauen (aus dem Ordner backend/):
#     uv sync --extra packaging
#     uv run --no-sync pyinstaller packaging/fmo-backend.spec --noconfirm --clean
# Ergebnis: dist/fmo-backend(.exe). scripts/build-sidecar.* kopiert es nach
# desktop/src-tauri/binaries/fmo-backend-<Ziel-Triple>(.exe), wie Tauri es erwartet.
# ruff: noqa
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

hiddenimports = [
    # Uvicorn lädt Protokoll-Implementierungen dynamisch.
    *collect_submodules("uvicorn"),
    # Alle eigenen Module (Router, Migrationen, Adapter werden teils dynamisch geladen).
    *collect_submodules("fmo"),
    # Keyring-Backends (Windows Credential Manager, macOS Keychain, Secret Service).
    *collect_submodules("keyring.backends"),
    *collect_submodules("reportlab.graphics"),
    "reportlab.pdfbase._fontdata_enc_winansi",
    "reportlab.pdfbase._fontdata_widths_helvetica",
    "reportlab.pdfbase._fontdata_widths_helveticabold",
]

datas = [
    # Alembic liest env.py, script.py.mako und die Revisionen als Dateien ein.
    *collect_data_files(
        "fmo.infrastructure.persistence",
        include_py_files=True,
        includes=["migrations/*.py", "migrations/*.mako", "migrations/versions/*.py"],
    ),
    *collect_data_files("reportlab"),
    # importlib.metadata: Versionsnummer der App und Entry-Points der Keyring-Backends.
    *copy_metadata("fritz-mesh-optimizer-backend"),
    *copy_metadata("keyring"),
    *copy_metadata("fritzconnection"),
]

a = Analysis(
    ["entry.py"],
    pathex=["../src"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Nur für Entwicklung/Tests – hält das Paket klein.
        "pytest",
        "mypy",
        "ruff",
        "importlinter",
        "tkinter",
        "IPython",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="fmo-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX-gepackte Programme lösen häufig Virenscanner-Fehlalarme aus.
    runtime_tmpdir=None,
    # Konsolenprogramm (stdin/stdout für den Handshake); Tauri startet es ohne sichtbares Fenster.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
