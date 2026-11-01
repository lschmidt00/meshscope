//! FRITZ! Mesh Optimizer – Desktop-Shell.
//!
//! Die Shell zeigt die React-Oberfläche in einem WebView und startet das Python-Backend als
//! Sidecar (siehe `sidecar`). Das Frontend erhält Adresse und Token über den Befehl
//! `get_backend_connection`; dem WebView werden keine weiteren Rechte gegeben (kein Shell-,
//! Dateisystem- oder Netzwerkzugriff über Tauri-Plugins).

mod commands;
pub mod sidecar;

use tauri::{Manager, RunEvent};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(sidecar::BackendState::new())
        .invoke_handler(tauri::generate_handler![commands::get_backend_connection])
        .setup(|app| {
            sidecar::start(app.handle().clone());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Fehler beim Initialisieren der Desktop-App");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<sidecar::BackendState>().shutdown();
        }
    });
}
