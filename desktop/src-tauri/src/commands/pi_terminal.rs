//! In-app terminal commands.
//!
//! Two surfaces, both streaming output to the frontend over a Tauri
//! `Channel`:
//!   * Managed pi-openai-proxy launcher — spawns the existing
//!     `scripts/pi-proxy.ps1` (the single source of truth for token/auth/
//!     model-enable setup) and streams its stdout/stderr live.
//!   * Advanced interactive PTY — a real shell wired to xterm.js for power
//!     users.
//!
//! Trust boundary note: the proxy and shell never change the egress path.
//! Only `{{TYPE_N}}`/synthetic content reaches a model, gated by the
//! sidecar's `/api/ask` trust enforcement. The PTY runs locally only.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use portable_pty::{native_pty_system, CommandBuilder, PtySize};
use serde::Serialize;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, State};

use crate::commands::sidecar::find_project_root_from;

/// Locked port the pi proxy listens on (matches scripts/pi-proxy.ps1).
pub const PI_PROXY_PORT: u16 = 4141;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

// ---------------------------------------------------------------------------
// Managed pi-proxy launcher
// ---------------------------------------------------------------------------

#[derive(Clone, Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum ProxyEvent {
    Log { stream: String, line: String },
    Exited,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProxyStatus {
    running: bool,
    port: u16,
}

pub struct PiProxy {
    child: Mutex<Option<Child>>,
}

impl PiProxy {
    pub fn new() -> Self {
        Self {
            child: Mutex::new(None),
        }
    }
}

impl Drop for PiProxy {
    fn drop(&mut self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut process) = guard.take() {
                kill_process_tree(&mut process);
            }
        }
    }
}

/// Resolve the pi-proxy launcher script. Override > packaged resource > dev tree.
fn resolve_proxy_script(app: &AppHandle) -> Result<PathBuf, String> {
    let script_name = if cfg!(windows) {
        "pi-proxy.ps1"
    } else {
        "pi-proxy.sh"
    };

    if let Ok(custom) = std::env::var("CLOAK_PI_PROXY_SCRIPT") {
        let candidate = PathBuf::from(custom);
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    if let Ok(resource_dir) = app.path().resource_dir() {
        let candidate = resource_dir.join("scripts").join(script_name);
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    let current_dir = std::env::current_dir().map_err(|error| error.to_string())?;
    let root = find_project_root_from(&current_dir)
        .ok_or_else(|| "Could not locate the project root for pi-proxy script.".to_string())?;
    let candidate = root.join("scripts").join(script_name);
    if candidate.is_file() {
        return Ok(candidate);
    }
    Err(format!(
        "pi-proxy launcher not found at {}",
        candidate.display()
    ))
}

#[tauri::command]
pub fn start_pi_proxy(
    app: AppHandle,
    on_event: Channel<ProxyEvent>,
    proxy: State<'_, PiProxy>,
) -> Result<ProxyStatus, String> {
    let mut guard = proxy
        .child
        .lock()
        .map_err(|_| "Pi proxy lock is poisoned.".to_string())?;

    if let Some(process) = guard.as_mut() {
        if process
            .try_wait()
            .map_err(|error| error.to_string())?
            .is_none()
        {
            return Ok(ProxyStatus {
                running: true,
                port: PI_PROXY_PORT,
            });
        }
        *guard = None;
    }

    let script = resolve_proxy_script(&app)?;
    let mut command = if cfg!(windows) {
        let mut c = Command::new("powershell");
        c.args([
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            &script.to_string_lossy(),
        ]);
        c
    } else {
        let mut c = Command::new("bash");
        c.arg(&script);
        c
    };

    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if let Some(dir) = script.parent().and_then(|p| p.parent()) {
        command.current_dir(dir);
    }

    // BYOK: inject the user's own MiniMax token-plan key (stored in the OS
    // keychain) so the proxy/pi agent can use it. Only the model choice
    // changes — raw document values never reach the model.
    if let Some(key) = crate::commands::secrets::provider_key("minimax") {
        command.env("MINIMAX_API_KEY", key);
    }

    #[cfg(windows)]
    command.creation_flags(CREATE_NO_WINDOW);

    let mut process = command
        .spawn()
        .map_err(|error| format!("Failed to launch pi-proxy: {error}"))?;

    if let Some(stdout) = process.stdout.take() {
        stream_reader(stdout, "stdout", on_event.clone());
    }
    if let Some(stderr) = process.stderr.take() {
        stream_reader(stderr, "stderr", on_event.clone());
    }

    *guard = Some(process);
    Ok(ProxyStatus {
        running: true,
        port: PI_PROXY_PORT,
    })
}

#[tauri::command]
pub fn stop_pi_proxy(proxy: State<'_, PiProxy>) -> Result<bool, String> {
    let mut guard = proxy
        .child
        .lock()
        .map_err(|_| "Pi proxy lock is poisoned.".to_string())?;
    let Some(mut process) = guard.take() else {
        return Ok(false);
    };
    kill_process_tree(&mut process);
    Ok(true)
}

#[tauri::command]
pub fn pi_proxy_status(proxy: State<'_, PiProxy>) -> Result<ProxyStatus, String> {
    let mut guard = proxy
        .child
        .lock()
        .map_err(|_| "Pi proxy lock is poisoned.".to_string())?;
    let running = match guard.as_mut() {
        Some(process) => process
            .try_wait()
            .map_err(|error| error.to_string())?
            .is_none(),
        None => false,
    };
    Ok(ProxyStatus {
        running,
        port: PI_PROXY_PORT,
    })
}

/// Spawn a thread that forwards each line from `reader` to the frontend, then
/// emits a single `Exited` event when the stream (process) ends. Only the
/// stdout reader emits `Exited` to avoid duplicate signals.
fn stream_reader<R: Read + Send + 'static>(reader: R, stream: &'static str, channel: Channel<ProxyEvent>) {
    thread::spawn(move || {
        let buffered = BufReader::new(reader);
        for line in buffered.lines() {
            match line {
                Ok(text) => {
                    let _ = channel.send(ProxyEvent::Log {
                        stream: stream.to_string(),
                        line: text,
                    });
                }
                Err(_) => break,
            }
        }
        if stream == "stdout" {
            let _ = channel.send(ProxyEvent::Exited);
        }
    });
}

/// Kill a child and (on Windows) its whole process tree, because the proxy
/// runs as a `bun` grandchild of the launcher shell.
fn kill_process_tree(process: &mut Child) {
    #[cfg(windows)]
    {
        let pid = process.id();
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
    }
    let _ = process.kill();
    let _ = process.wait();
}

// ---------------------------------------------------------------------------
// Advanced interactive PTY
// ---------------------------------------------------------------------------

#[derive(Clone, Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum PtyEvent {
    Data { data: String },
    Exited,
}

pub struct PtySession {
    writer: Mutex<Option<Box<dyn Write + Send>>>,
    master: Mutex<Option<Box<dyn portable_pty::MasterPty + Send>>>,
    child: Mutex<Option<Box<dyn portable_pty::Child + Send + Sync>>>,
}

impl PtySession {
    pub fn new() -> Self {
        Self {
            writer: Mutex::new(None),
            master: Mutex::new(None),
            child: Mutex::new(None),
        }
    }

    fn shutdown(&self) {
        if let Ok(mut child) = self.child.lock() {
            if let Some(mut process) = child.take() {
                let _ = process.kill();
            }
        }
        if let Ok(mut writer) = self.writer.lock() {
            *writer = None;
        }
        if let Ok(mut master) = self.master.lock() {
            *master = None;
        }
    }
}

impl Drop for PtySession {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn default_shell() -> CommandBuilder {
    if cfg!(windows) {
        // Prefer PowerShell; it is always present on Windows 10+.
        CommandBuilder::new("powershell.exe")
    } else {
        let shell = std::env::var("SHELL").unwrap_or_else(|_| "/bin/bash".to_string());
        CommandBuilder::new(shell)
    }
}

#[tauri::command]
pub fn pty_open(
    app: AppHandle,
    rows: u16,
    cols: u16,
    on_event: Channel<PtyEvent>,
    session: State<'_, PtySession>,
) -> Result<(), String> {
    // Replace any prior session.
    session.shutdown();

    let pty_system = native_pty_system();
    let pair = pty_system
        .openpty(PtySize {
            rows: rows.max(1),
            cols: cols.max(1),
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|error| format!("Failed to open PTY: {error}"))?;

    let mut cmd = default_shell();
    if let Ok(current) = std::env::current_dir() {
        let root = find_project_root_from(&current).unwrap_or(current);
        cmd.cwd(root);
    } else if let Ok(home) = app.path().home_dir() {
        cmd.cwd(home);
    }

    let child = pair
        .slave
        .spawn_command(cmd)
        .map_err(|error| format!("Failed to spawn shell: {error}"))?;
    drop(pair.slave);

    let mut reader = pair
        .master
        .try_clone_reader()
        .map_err(|error| format!("Failed to read PTY: {error}"))?;
    let writer = pair
        .master
        .take_writer()
        .map_err(|error| format!("Failed to write PTY: {error}"))?;

    *session
        .writer
        .lock()
        .map_err(|_| "PTY writer lock poisoned.".to_string())? = Some(writer);
    *session
        .child
        .lock()
        .map_err(|_| "PTY child lock poisoned.".to_string())? = Some(child);
    *session
        .master
        .lock()
        .map_err(|_| "PTY master lock poisoned.".to_string())? = Some(pair.master);

    thread::spawn(move || {
        let mut buffer = [0u8; 4096];
        loop {
            match reader.read(&mut buffer) {
                Ok(0) => break,
                Ok(n) => {
                    let chunk = String::from_utf8_lossy(&buffer[..n]).to_string();
                    if on_event.send(PtyEvent::Data { data: chunk }).is_err() {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
        let _ = on_event.send(PtyEvent::Exited);
    });

    Ok(())
}

#[tauri::command]
pub fn pty_write(data: String, session: State<'_, PtySession>) -> Result<(), String> {
    let mut guard = session
        .writer
        .lock()
        .map_err(|_| "PTY writer lock poisoned.".to_string())?;
    let writer = guard.as_mut().ok_or("No active PTY session.".to_string())?;
    writer
        .write_all(data.as_bytes())
        .map_err(|error| error.to_string())?;
    writer.flush().map_err(|error| error.to_string())?;
    Ok(())
}

#[tauri::command]
pub fn pty_resize(rows: u16, cols: u16, session: State<'_, PtySession>) -> Result<(), String> {
    let guard = session
        .master
        .lock()
        .map_err(|_| "PTY master lock poisoned.".to_string())?;
    if let Some(master) = guard.as_ref() {
        master
            .resize(PtySize {
                rows: rows.max(1),
                cols: cols.max(1),
                pixel_width: 0,
                pixel_height: 0,
            })
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[tauri::command]
pub fn pty_kill(session: State<'_, PtySession>) -> Result<(), String> {
    session.shutdown();
    Ok(())
}
