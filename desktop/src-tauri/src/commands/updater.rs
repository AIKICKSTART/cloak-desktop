//! Manual "check for updates" Tauri command. Wraps the
//! `tauri-plugin-updater` API so the frontend can offer a "Check for
//! updates" button alongside the plugin's auto-check on launch.
//!
//! Implements the manual-check leg of R3 / ADR-0006. Cadence:
//! plugin auto-checks on launch + every 24h; this command lets the
//! user force a check at any time.
//!
//! On signature-verification failure the plugin refuses the update;
//! we surface that as a `CheckOutcome::SignatureInvalid` so the
//! frontend can show the user a clear refusal rather than a generic
//! transport error.

use serde::Serialize;
use tauri::AppHandle;
use tauri_plugin_updater::UpdaterExt;

#[derive(Debug, Serialize)]
#[serde(tag = "kind", rename_all = "camelCase")]
pub enum CheckOutcome {
    /// No update available; current version is latest.
    UpToDate,
    /// Update found and ready to download.
    UpdateAvailable {
        /// Semver from the manifest.
        version: String,
        /// Human-readable release notes (may be markdown).
        notes: Option<String>,
        /// Manifest pub_date as raw string. Frontend renders.
        pub_date: Option<String>,
    },
    /// Updater plugin returned an error. `message` is a sanitised
    /// description suitable for the user-visible UI; the original
    /// error is logged at the Tauri layer for ops triage.
    Error { message: String },
    /// The signature on the downloaded payload did not verify against
    /// the pinned pubkey. ADR-0006 says we refuse + emit a Sentry
    /// event; this variant is the frontend surface for that case.
    SignatureInvalid,
}

/// Trigger a manual update check. The plugin's polling loop runs
/// independently; this is for the "Check for updates" menu item.
#[tauri::command]
pub async fn check_for_updates(app: AppHandle) -> Result<CheckOutcome, String> {
    match app.updater() {
        Err(error) => Ok(CheckOutcome::Error {
            message: format!("updater plugin unavailable: {error}"),
        }),
        Ok(updater) => match updater.check().await {
            Ok(Some(update)) => Ok(CheckOutcome::UpdateAvailable {
                version: update.version.clone(),
                notes: update.body.clone(),
                pub_date: update.date.map(|date| date.to_string()),
            }),
            Ok(None) => Ok(CheckOutcome::UpToDate),
            Err(error) => {
                let message = error.to_string();
                if message.contains("signature") || message.contains("Signature") {
                    return Ok(CheckOutcome::SignatureInvalid);
                }
                Ok(CheckOutcome::Error { message })
            }
        },
    }
}
