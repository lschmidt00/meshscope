//! Start und Überwachung des Python-Backends (Sidecar `fmo-backend`).
//!
//! Ablauf (docs/10-desktop-app.md):
//! 1. Zufälligen API-Token erzeugen (32 Byte, hex) – gilt für die gesamte App-Sitzung.
//! 2. `fmo-backend --port 0 --token-stdin --exit-with-parent` starten, Token als erste Zeile
//!    auf stdin schreiben. stdin bleibt offen: Schließt es sich (App beendet oder abgestürzt),
//!    fährt das Backend selbst geordnet herunter.
//! 3. Die erste stdout-Zeile `{"event":"ready","host":…,"port":…}` auswerten und den Status
//!    auf `Ready` setzen. stderr (JSON-Logs) wird laufend gelesen, damit die Pipe nie voll läuft;
//!    die letzten Zeilen dienen als Fehlermeldung, falls der Start scheitert.
//! 4. Endet der Prozess unerwartet, wird er höchstens `MAX_RESTARTS`-mal neu gestartet.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use tokio::sync::watch;

/// Name des Sidecars wie in `tauri.conf.json` → `bundle.externalBin` (ohne Ziel-Triple).
pub const SIDECAR: &str = "fmo-backend";
/// Höchstzahl automatischer Neustarts pro App-Sitzung.
pub const MAX_RESTARTS: u32 = 3;
/// Maximale Wartezeit auf die Start-Meldung (Einzeldatei-Programme entpacken sich zuerst).
pub const READY_TIMEOUT: Duration = Duration::from_secs(60);
const STDERR_TAIL_LINES: usize = 20;
/// Zusätzliche CORS-Origin für den Vite-Entwicklungsserver (nur in Debug-Builds).
const DEV_CORS_ORIGINS: &str =
    "tauri://localhost,http://tauri.localhost,https://tauri.localhost,http://localhost:5173";

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BackendConnection {
    pub base_url: String,
    pub token: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum BackendStatus {
    Starting,
    Ready(BackendConnection),
    Failed(String),
}

#[derive(Debug, PartialEq, Eq)]
pub struct ReadyMessage {
    pub host: String,
    pub port: u16,
    pub version: Option<String>,
}

#[derive(Deserialize)]
struct RawReady {
    event: String,
    host: String,
    port: u16,
    #[serde(default)]
    version: Option<String>,
}

/// Wertet eine stdout-Zeile aus; `None`, wenn es nicht die Start-Meldung ist.
pub fn parse_ready_line(line: &str) -> Option<ReadyMessage> {
    let raw: RawReady = serde_json::from_str(line.trim()).ok()?;
    (raw.event == "ready" && raw.port != 0).then_some(ReadyMessage {
        host: raw.host,
        port: raw.port,
        version: raw.version,
    })
}

/// Basis-URL des Backends; IPv6-Adressen werden in eckige Klammern gesetzt.
pub fn base_url(host: &str, port: u16) -> String {
    if host.contains(':') {
        format!("http://[{host}]:{port}")
    } else {
        format!("http://{host}:{port}")
    }
}

/// Kryptografisch zufälliger Token: 32 Byte als 64 Hex-Zeichen (Backend verlangt ≥ 32 Zeichen).
pub fn generate_token() -> String {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect("Betriebssystem liefert keine Zufallszahlen");
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// Wartezeit vor dem n-ten Neustart (1 s, 2 s, 4 s).
pub fn restart_delay(attempt: u32) -> Duration {
    Duration::from_secs(1u64 << attempt.saturating_sub(1).min(4))
}

/// Gemeinsamer Zustand: Status (beobachtbar), laufender Prozess, Token.
pub struct BackendState {
    status: watch::Sender<BackendStatus>,
    child: Mutex<Option<CommandChild>>,
    shutting_down: AtomicBool,
    token: String,
}

impl BackendState {
    pub fn new() -> Self {
        Self::with_token(generate_token())
    }

    pub fn with_token(token: String) -> Self {
        let (status, _) = watch::channel(BackendStatus::Starting);
        Self {
            status,
            child: Mutex::new(None),
            shutting_down: AtomicBool::new(false),
            token,
        }
    }

    pub fn token(&self) -> &str {
        &self.token
    }

    pub fn subscribe(&self) -> watch::Receiver<BackendStatus> {
        self.status.subscribe()
    }

    pub fn set_status(&self, status: BackendStatus) {
        self.status.send_replace(status);
    }

    pub fn is_shutting_down(&self) -> bool {
        self.shutting_down.load(Ordering::SeqCst)
    }

    fn store_child(&self, child: CommandChild) -> Result<(), CommandChild> {
        let mut slot = self.child.lock().unwrap_or_else(|e| e.into_inner());
        if self.is_shutting_down() {
            return Err(child);
        }
        *slot = Some(child);
        Ok(())
    }

    fn take_child(&self) -> Option<CommandChild> {
        self.child.lock().unwrap_or_else(|e| e.into_inner()).take()
    }

    /// Beendet das Backend beim Schließen der App. Das Schließen von stdin löst zusätzlich
    /// das geordnete Herunterfahren im Backend aus (`--exit-with-parent`).
    pub fn shutdown(&self) {
        self.shutting_down.store(true, Ordering::SeqCst);
        if let Some(child) = self.take_child() {
            log::info!("Beende Backend (PID {})", child.pid());
            if let Err(error) = child.kill() {
                log::warn!("Backend ließ sich nicht beenden: {error}");
            }
        }
    }
}

impl Default for BackendState {
    fn default() -> Self {
        Self::new()
    }
}

/// Wartet auf den Status `Ready` bzw. `Failed` – höchstens `timeout`.
pub async fn wait_for_connection(
    mut status: watch::Receiver<BackendStatus>,
    timeout: Duration,
) -> Result<BackendConnection, String> {
    let wait = async {
        loop {
            match &*status.borrow_and_update() {
                BackendStatus::Ready(connection) => return Ok(connection.clone()),
                BackendStatus::Failed(message) => return Err(message.clone()),
                BackendStatus::Starting => {}
            }
            if status.changed().await.is_err() {
                return Err("Die Verbindung zum Backend wurde beendet.".to_string());
            }
        }
    };
    tokio::time::timeout(timeout, wait)
        .await
        .map_err(|_| "Das Backend ist nicht rechtzeitig gestartet.".to_string())?
}

/// Startet die Überwachung im Hintergrund.
pub fn start(app: AppHandle) {
    tauri::async_runtime::spawn(supervise(app));
}

async fn supervise(app: AppHandle) {
    let mut restarts = 0;
    loop {
        let reason = run_once(&app).await;
        let state = app.state::<BackendState>();
        if state.is_shutting_down() {
            return;
        }
        if restarts >= MAX_RESTARTS {
            log::error!("Backend endgültig ausgefallen: {reason}");
            state.set_status(BackendStatus::Failed(format!(
                "Das Backend ist nach {MAX_RESTARTS} Neustarts erneut ausgefallen. \
                 Bitte die App neu starten. Ursache: {reason}"
            )));
            return;
        }
        restarts += 1;
        log::warn!("Backend beendet ({reason}) – Neustart {restarts}/{MAX_RESTARTS}");
        state.set_status(BackendStatus::Starting);
        tokio::time::sleep(restart_delay(restarts)).await;
    }
}

/// Startet das Backend einmal und kehrt zurück, sobald es endet (mit Begründung).
async fn run_once(app: &AppHandle) -> String {
    let state = app.state::<BackendState>();
    let command = match app.shell().sidecar(SIDECAR) {
        Ok(command) => command,
        Err(error) => return format!("Sidecar nicht gefunden: {error}"),
    };
    let mut command = command.args(["--port", "0", "--token-stdin", "--exit-with-parent"]);
    if cfg!(debug_assertions) {
        command = command.env("FMO_CORS_ORIGINS", DEV_CORS_ORIGINS);
    }
    let (mut events, mut child) = match command.spawn() {
        Ok(spawned) => spawned,
        Err(error) => return format!("Start fehlgeschlagen: {error}"),
    };
    if let Err(error) = child.write(format!("{}\n", state.token()).as_bytes()) {
        let _ = child.kill();
        return format!("Token konnte nicht übergeben werden: {error}");
    }
    let pid = child.pid();
    if let Err(child) = state.store_child(child) {
        let _ = child.kill();
        return "App wird beendet".to_string();
    }
    log::info!("Backend gestartet (PID {pid})");

    let mut tail: VecDeque<String> = VecDeque::with_capacity(STDERR_TAIL_LINES);
    let mut ready = false;
    let deadline = tokio::time::sleep(READY_TIMEOUT);
    tokio::pin!(deadline);

    loop {
        tokio::select! {
            event = events.recv() => match event {
                Some(CommandEvent::Stdout(bytes)) => {
                    for line in String::from_utf8_lossy(&bytes).lines() {
                        if ready {
                            continue;
                        }
                        if let Some(message) = parse_ready_line(line) {
                            ready = true;
                            log::info!(
                                "Backend bereit auf Port {} (Version {})",
                                message.port,
                                message.version.as_deref().unwrap_or("?")
                            );
                            state.set_status(BackendStatus::Ready(BackendConnection {
                                base_url: base_url(&message.host, message.port),
                                token: state.token().to_string(),
                            }));
                        }
                    }
                }
                Some(CommandEvent::Stderr(bytes)) => {
                    for line in String::from_utf8_lossy(&bytes).lines() {
                        if tail.len() == STDERR_TAIL_LINES {
                            tail.pop_front();
                        }
                        tail.push_back(line.to_string());
                    }
                }
                Some(CommandEvent::Error(error)) => tail.push_back(error),
                Some(CommandEvent::Terminated(payload)) => {
                    state.take_child();
                    return describe_exit(payload.code, payload.signal, &tail);
                }
                Some(_) => {}
                None => {
                    state.take_child();
                    return describe_exit(None, None, &tail);
                }
            },
            () = &mut deadline, if !ready => {
                if let Some(child) = state.take_child() {
                    let _ = child.kill();
                }
                return format!(
                    "keine Startmeldung innerhalb von {} s{}",
                    READY_TIMEOUT.as_secs(),
                    tail_suffix(&tail)
                );
            }
        }
    }
}

fn describe_exit(code: Option<i32>, signal: Option<i32>, tail: &VecDeque<String>) -> String {
    let status = match (code, signal) {
        (Some(code), _) => format!("Exit-Code {code}"),
        (None, Some(signal)) => format!("Signal {signal}"),
        (None, None) => "unbekannter Grund".to_string(),
    };
    format!("{status}{}", tail_suffix(tail))
}

fn tail_suffix(tail: &VecDeque<String>) -> String {
    match tail.back() {
        Some(last) => format!(" – letzte Meldung: {last}"),
        None => String::new(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ready_line() {
        let line = r#"{"event": "ready", "host": "127.0.0.1", "port": 53127, "version": "0.1.0"}"#;
        assert_eq!(
            parse_ready_line(line),
            Some(ReadyMessage {
                host: "127.0.0.1".into(),
                port: 53127,
                version: Some("0.1.0".into()),
            })
        );
        assert_eq!(
            parse_ready_line(r#"  {"event":"ready","host":"::1","port":1}  "#).map(|m| m.port),
            Some(1)
        );
    }

    #[test]
    fn ignores_other_lines() {
        assert_eq!(parse_ready_line(""), None);
        assert_eq!(parse_ready_line("Konfigurationsfehler"), None);
        assert_eq!(
            parse_ready_line(r#"{"event":"log","host":"x","port":1}"#),
            None
        );
        assert_eq!(
            parse_ready_line(r#"{"event":"ready","host":"x","port":0}"#),
            None
        );
        assert_eq!(parse_ready_line(r#"{"event":"ready","port":1}"#), None);
    }

    #[test]
    fn builds_base_url() {
        assert_eq!(base_url("127.0.0.1", 8000), "http://127.0.0.1:8000");
        assert_eq!(base_url("::1", 8000), "http://[::1]:8000");
    }

    #[test]
    fn token_is_random_hex() {
        let a = generate_token();
        let b = generate_token();
        assert_eq!(a.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, b);
    }

    #[test]
    fn restart_delay_grows_and_is_capped() {
        assert_eq!(restart_delay(1), Duration::from_secs(1));
        assert_eq!(restart_delay(2), Duration::from_secs(2));
        assert_eq!(restart_delay(3), Duration::from_secs(4));
        assert_eq!(restart_delay(20), Duration::from_secs(16));
    }

    #[test]
    fn exit_description_includes_last_stderr_line() {
        let mut tail = VecDeque::new();
        assert_eq!(describe_exit(Some(2), None, &tail), "Exit-Code 2");
        tail.push_back("erste".to_string());
        tail.push_back("Konfigurationsfehler: Token zu kurz".to_string());
        assert_eq!(
            describe_exit(None, Some(9), &tail),
            "Signal 9 – letzte Meldung: Konfigurationsfehler: Token zu kurz"
        );
        assert_eq!(
            describe_exit(None, None, &VecDeque::new()),
            "unbekannter Grund"
        );
    }

    #[tokio::test]
    async fn waits_until_ready() {
        let state = BackendState::with_token("t".repeat(64));
        let receiver = state.subscribe();
        let connection = BackendConnection {
            base_url: "http://127.0.0.1:1".into(),
            token: state.token().to_string(),
        };
        let expected = connection.clone();
        let waiter = tokio::spawn(wait_for_connection(receiver, Duration::from_secs(5)));
        tokio::time::sleep(Duration::from_millis(20)).await;
        state.set_status(BackendStatus::Ready(connection));
        assert_eq!(waiter.await.unwrap(), Ok(expected));
    }

    #[tokio::test]
    async fn reports_failure_and_timeout() {
        let state = BackendState::with_token("t".repeat(64));
        state.set_status(BackendStatus::Failed("kaputt".into()));
        assert_eq!(
            wait_for_connection(state.subscribe(), Duration::from_secs(1)).await,
            Err("kaputt".to_string())
        );
        state.set_status(BackendStatus::Starting);
        let result = wait_for_connection(state.subscribe(), Duration::from_millis(20)).await;
        assert_eq!(
            result,
            Err("Das Backend ist nicht rechtzeitig gestartet.".to_string())
        );
    }

    #[test]
    fn connection_serializes_camel_case() {
        let json = serde_json::to_string(&BackendConnection {
            base_url: "http://127.0.0.1:1".into(),
            token: "abc".into(),
        })
        .unwrap();
        assert_eq!(json, r#"{"baseUrl":"http://127.0.0.1:1","token":"abc"}"#);
    }

    #[test]
    fn shutdown_without_child_is_harmless() {
        let state = BackendState::default();
        assert!(!state.is_shutting_down());
        state.shutdown();
        assert!(state.is_shutting_down());
    }
}
