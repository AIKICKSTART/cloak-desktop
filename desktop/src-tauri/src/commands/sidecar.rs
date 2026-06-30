use crate::commands::base_url::{can_connect_to_local_port, compose_base_url, SidecarPort};
use serde::Serialize;
use std::fs::{self, OpenOptions};
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Manager, State};

/// Short timeout for the graceful-shutdown HTTP call.  The sidecar should
/// respond within one second once the fsync completes; if it does not we
/// fall through to process.kill() immediately.
const SHUTDOWN_HTTP_TIMEOUT: Duration = Duration::from_secs(3);

const SIDECAR_STARTUP_POLL_ATTEMPTS: usize = 180;
const SIDECAR_STARTUP_POLL_INTERVAL: Duration = Duration::from_millis(250);
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub struct ManagedSidecar {
    child: Mutex<Option<Child>>,
    token: Mutex<Option<String>>,
}

impl ManagedSidecar {
    pub fn new() -> Self {
        Self {
            child: Mutex::new(None),
            token: Mutex::new(None),
        }
    }

    pub fn current_token(&self) -> Option<String> {
        self.token.lock().ok().and_then(|guard| guard.clone())
    }
}

impl Drop for ManagedSidecar {
    fn drop(&mut self) {
        if let Ok(mut child) = self.child.lock() {
            if let Some(mut process) = child.take() {
                // Best-effort graceful shutdown: the port is not stored in
                // ManagedSidecar so we cannot call request_graceful_shutdown
                // here.  stop_managed_sidecar should be called explicitly
                // (via Tauri on-window-close) before drop runs; this path
                // is the final safety net.
                let _ = process.kill();
                let _ = process.wait();
            }
        }
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SidecarLaunchStatus {
    base_url: String,
    port_open: bool,
    managed: bool,
    message: String,
    auth_token: Option<String>,
}

#[tauri::command]
pub fn ensure_sidecar_running(
    app: AppHandle,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<SidecarLaunchStatus, String> {
    let port = port.inner().0;
    let base_url = compose_base_url(port);

    if can_connect_to_local_port(port) {
        return Ok(SidecarLaunchStatus {
            base_url,
            port_open: true,
            managed: false,
            message: "Sidecar is already listening on the local port.".to_string(),
            auth_token: None,
        });
    }

    let mut child = sidecar
        .child
        .lock()
        .map_err(|_| "Sidecar process lock is poisoned.".to_string())?;

    if let Some(process) = child.as_mut() {
        if process
            .try_wait()
            .map_err(|error| error.to_string())?
            .is_none()
        {
            let auth_token = sidecar.token.lock().ok().and_then(|token| token.clone());
            return Ok(SidecarLaunchStatus {
                base_url,
                port_open: false,
                managed: true,
                message: "Managed sidecar process is starting.".to_string(),
                auth_token,
            });
        }
        *child = None;
    }

    let app_data_dir = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("Failed to resolve app data dir: {error}"))?;
    fs::create_dir_all(&app_data_dir).map_err(|error| {
        format!(
            "Failed to create app data dir {}: {error}",
            app_data_dir.display()
        )
    })?;
    fs::create_dir_all(app_data_dir.join("uploads"))
        .map_err(|error| format!("Failed to create sidecar upload dir: {error}"))?;

    let stdout = OpenOptions::new()
        .create(true)
        .append(true)
        .open(app_data_dir.join("sidecar.out.log"))
        .map_err(|error| format!("Failed to open sidecar stdout log: {error}"))?;
    let stderr = OpenOptions::new()
        .create(true)
        .append(true)
        .open(app_data_dir.join("sidecar.err.log"))
        .map_err(|error| format!("Failed to open sidecar stderr log: {error}"))?;

    let launch = resolve_sidecar_launch(&app, port, &app_data_dir)?;
    let auth_token = local_api_token();
    let mut command = Command::new(&launch.executable);
    command
        .args(&launch.args)
        .current_dir(&launch.current_dir)
        .env("SIDECAR_HOST", "127.0.0.1")
        .env("SIDECAR_PORT", port.to_string())
        .env("CLOAK_UPLOAD_DIR", app_data_dir.join("uploads"))
        // Pin the burn-protocol audit log to the app-data dir so the
        // sidecar never resolves it relative to its own install/package
        // directory (S21/S27). Same location the CWD-relative fallback
        // used to produce when current_dir was app_data_dir.
        .env(
            "CLOAK_AUDIT_LOG",
            app_data_dir.join("data").join("burn_protocol.jsonl"),
        )
        .env("CLOAK_LOCAL_API_TOKEN", &auth_token)
        .stdin(Stdio::null())
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));

    // BYOK: inject the user's own OpenRouter key (OS keychain) if the
    // environment does not already provide one. The sidecar uses it only as a
    // remote-inference fallback; the trust boundary is unaffected.
    if std::env::var("OPENROUTER_API_KEY").is_err() {
        if let Some(key) = crate::commands::secrets::provider_key("openrouter") {
            command.env("OPENROUTER_API_KEY", key);
        }
    }

    #[cfg(windows)]
    command.creation_flags(CREATE_NO_WINDOW);

    let process = command.spawn().map_err(|error| {
        format!(
            "Failed to launch sidecar from {}: {error}",
            launch.current_dir.display()
        )
    })?;

    *child = Some(process);
    if let Ok(mut stored_token) = sidecar.token.lock() {
        *stored_token = Some(auth_token.clone());
    }
    drop(child);

    for _ in 0..SIDECAR_STARTUP_POLL_ATTEMPTS {
        thread::sleep(SIDECAR_STARTUP_POLL_INTERVAL);
        if can_connect_to_local_port(port) {
            return Ok(SidecarLaunchStatus {
                base_url,
                port_open: true,
                managed: true,
                message: format!("Managed {} sidecar started.", launch.mode),
                auth_token: Some(auth_token),
            });
        }
    }

    Ok(SidecarLaunchStatus {
        base_url,
        port_open: false,
        managed: true,
        message: format!(
            "Managed {} sidecar was launched but is not listening yet.",
            launch.mode
        ),
        auth_token: Some(auth_token),
    })
}

#[tauri::command]
pub fn stop_managed_sidecar(
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<bool, String> {
    let port = port.inner().0;
    let token = sidecar.current_token();

    let mut child = sidecar
        .child
        .lock()
        .map_err(|_| "Sidecar process lock is poisoned.".to_string())?;

    let Some(mut process) = child.take() else {
        return Ok(false);
    };

    // Attempt graceful shutdown: POST /api/shutdown so the sidecar can
    // fsync the encrypted audit log before the process exits.  We give it
    // SHUTDOWN_HTTP_TIMEOUT to respond; if the call fails or times out we
    // fall back to process.kill() immediately — the audit log may lose the
    // last buffered lines but the process is still cleaned up.
    let graceful = request_graceful_shutdown(port, token.as_deref());
    if graceful {
        // Give the sidecar a moment to exit on its own after the HTTP
        // response.  200 ms is usually enough; we poll up to 1 s.
        let deadline = std::time::Instant::now() + Duration::from_secs(1);
        loop {
            thread::sleep(Duration::from_millis(100));
            match process.try_wait() {
                Ok(Some(_)) => {
                    // Process exited cleanly.
                    if let Ok(mut token) = sidecar.token.lock() {
                        *token = None;
                    }
                    return Ok(true);
                }
                Ok(None) => {}
                Err(_) => break,
            }
            if std::time::Instant::now() >= deadline {
                break;
            }
        }
    }

    // Fallback: force-kill the process.
    let _ = process.kill();
    let _ = process.wait();
    if let Ok(mut token) = sidecar.token.lock() {
        *token = None;
    }
    Ok(true)
}

/// POST /api/shutdown to the sidecar.  Returns true if the sidecar replied
/// with HTTP 2xx, false on any error (connection refused, timeout, etc.).
/// Never panics.
fn request_graceful_shutdown(port: u16, token: Option<&str>) -> bool {
    let url = format!("http://127.0.0.1:{port}/api/shutdown");

    let client = match reqwest::blocking::Client::builder()
        .timeout(SHUTDOWN_HTTP_TIMEOUT)
        .build()
    {
        Ok(c) => c,
        Err(_) => return false,
    };

    let mut req = client.post(&url);
    if let Some(t) = token {
        req = req.bearer_auth(t);
    }

    match req.send() {
        Ok(resp) => resp.status().is_success(),
        Err(_) => false,
    }
}

fn resolve_project_root() -> Result<PathBuf, String> {
    if let Ok(root) = std::env::var("CLOAK_PROJECT_ROOT") {
        let candidate = PathBuf::from(root);
        if is_project_root(&candidate) {
            return Ok(candidate);
        }
    }

    let current_dir = std::env::current_dir().map_err(|error| error.to_string())?;
    find_project_root_from(&current_dir).ok_or_else(|| {
        format!(
            "Could not find sidecar/pyproject.toml from {}",
            current_dir.display()
        )
    })
}

struct SidecarLaunch {
    executable: PathBuf,
    args: Vec<String>,
    current_dir: PathBuf,
    mode: &'static str,
}

fn resolve_sidecar_launch(
    app: &AppHandle,
    port: u16,
    app_data_dir: &Path,
) -> Result<SidecarLaunch, String> {
    if let Ok(executable) = std::env::var("CLOAK_SIDECAR_BIN") {
        return Ok(SidecarLaunch {
            executable: PathBuf::from(executable),
            args: Vec::new(),
            current_dir: app_data_dir.to_path_buf(),
            mode: "external",
        });
    }

    if let Ok(resource_dir) = app.path().resource_dir() {
        let sidecar_dir = resource_dir.join("sidecar");
        let binary = sidecar_dir.join(sidecar_binary_name());
        if binary.is_file() {
            return Ok(SidecarLaunch {
                executable: binary,
                args: Vec::new(),
                current_dir: app_data_dir.to_path_buf(),
                mode: "packaged",
            });
        }
    }

    let project_root = resolve_project_root()?;
    let sidecar_dir = project_root.join("sidecar");
    let uv_bin = std::env::var("CLOAK_UV_BIN").unwrap_or_else(|_| "uv".to_string());
    Ok(SidecarLaunch {
        executable: PathBuf::from(uv_bin),
        args: vec![
            "run".to_string(),
            "uvicorn".to_string(),
            "app.main:app".to_string(),
            "--host".to_string(),
            "127.0.0.1".to_string(),
            "--port".to_string(),
            port.to_string(),
        ],
        current_dir: sidecar_dir,
        mode: "dev",
    })
}

fn sidecar_binary_name() -> &'static str {
    if cfg!(windows) {
        "cloak-sidecar.exe"
    } else {
        "cloak-sidecar"
    }
}

fn local_api_token() -> String {
    // ADR-0009: panic on getrandom failure rather than fall back to a predictable
    // token. A broken-entropy host cannot run a security-sensitive app safely.
    if let Ok(env_token) = std::env::var("CLOAK_LOCAL_API_TOKEN") {
        return env_token;
    }
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect(
        "getrandom failed; refusing to start with predictable token. \
         This indicates a serious entropy-source problem on the host. \
         See docs/adr/0009-token-panic-policy.md",
    );
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

pub fn find_project_root_from(start: &Path) -> Option<PathBuf> {
    for ancestor in start.ancestors() {
        if is_project_root(ancestor) {
            return Some(ancestor.to_path_buf());
        }
    }
    None
}

fn is_project_root(path: &Path) -> bool {
    path.join("sidecar").join("pyproject.toml").is_file()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_project_root_from_src_tauri_dir() {
        let current = std::env::current_dir().expect("current dir");
        let root = find_project_root_from(&current).expect("project root");
        assert!(root.join("sidecar").join("pyproject.toml").is_file());
    }

    #[test]
    fn sidecar_binary_name_matches_platform_suffix() {
        assert_eq!(
            sidecar_binary_name(),
            format!("cloak-sidecar{}", std::env::consts::EXE_SUFFIX)
        );
    }
}
