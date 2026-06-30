use serde::Serialize;

use crate::pii_core::core_mode::CloakCore;

/// Tauri-facing snapshot of the active core mode. The frontend uses
/// this to render a dev-only badge and to gate any UI that requires
/// the Rust runtime path (none in v0.2.0).
#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CoreModeStatus {
    /// Canonical label for the active mode (`python` | `rust` | `dual`).
    pub mode: &'static str,
    /// True when `CLOAK_CORE=dual`. Frontend may show a "comparing
    /// runtimes" indicator.
    pub emits_diff: bool,
    /// True when the user requested `rust` but no Rust runtime is wired
    /// in this build. v0.2.0 always sets this for `rust` mode; future
    /// releases flip it to `false` once R2-runtime substories land.
    pub rust_runtime_unavailable: bool,
}

/// Resolve `CLOAK_CORE` and report its effective status.
#[tauri::command]
pub fn cloak_core_mode() -> CoreModeStatus {
    let mode = CloakCore::from_env();
    CoreModeStatus {
        mode: mode.label(),
        emits_diff: mode.emits_diff(),
        rust_runtime_unavailable: matches!(mode, CloakCore::Rust),
    }
}
