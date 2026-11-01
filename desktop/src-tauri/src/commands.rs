//! Tauri-Befehle für das Frontend.

use std::time::Duration;

use tauri::State;

use crate::sidecar::{wait_for_connection, BackendConnection, BackendState, READY_TIMEOUT};

/// Liefert Basis-URL und Token des lokalen Backends; wartet, bis es bereit ist.
/// Fehler werden als deutscher Text an das Frontend gegeben.
#[tauri::command]
pub async fn get_backend_connection(
    state: State<'_, BackendState>,
) -> Result<BackendConnection, String> {
    // Etwas länger als der Start-Timeout, damit ein Neustart noch abgewartet wird.
    wait_for_connection(state.subscribe(), READY_TIMEOUT + Duration::from_secs(30)).await
}
