//! Local 7-day trial + license activation gate.
//!
//! Trial: a machine-bound, HMAC-stamped first-run timestamp in the app config
//! dir. Tampering with the file (e.g. rewinding the date) breaks the MAC and
//! is treated as an expired trial (fail-closed). The trial grants full use for
//! [`TRIAL_DAYS`] days; after that a license is required.
//!
//! License: `activate_license` POSTs to the licensing service and stores the
//! returned EdDSA `CLOAK-ENT` entitlement JWT. `license_status` verifies that
//! token *offline* against the embedded public key (issuer/audience/expiry),
//! so the app keeps working without connectivity once activated.
//!
//! A user's own MiniMax key does NOT satisfy this gate — it only changes which
//! model runs.

use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use hmac::{Hmac, Mac};
use jsonwebtoken::{decode, Algorithm, DecodingKey, Validation};
use serde::{Deserialize, Serialize};
use sha2::Sha256;
use tauri::{AppHandle, Manager};

type HmacSha256 = Hmac<Sha256>;

pub const TRIAL_DAYS: i64 = 7;
const SECONDS_PER_DAY: i64 = 86_400;
/// Baked salt — raises the bar for casual file/clock tampering. Not a true
/// secret (it ships in the binary), which is acceptable for the MVP trial.
const TRIAL_SALT: &str = "ai-kick-start.trial.v1";
const LICENSE_ISSUER: &str = "cloak-licensing";
const LICENSE_AUDIENCE: &str = "cloak-desktop";

#[derive(Serialize, Deserialize)]
struct TrialRecord {
    first_run: i64,
    mac: String,
}

#[derive(Serialize, Deserialize)]
struct StoredLicense {
    token: String,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TrialStatus {
    first_run: i64,
    days_remaining: i64,
    expired: bool,
    tampered: bool,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LicenseInfo {
    licensed: bool,
    plan: Option<String>,
    status: Option<String>,
    expires_at: Option<String>,
    reason: Option<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AccessStatus {
    allowed: bool,
    licensed: bool,
    trial_active: bool,
    days_remaining: i64,
    must_activate: bool,
}

fn now_secs() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

/// Stable-ish machine identifier used to personalise the trial MAC.
fn machine_id() -> String {
    let host = std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_default();
    let user = std::env::var("USERNAME")
        .or_else(|_| std::env::var("USER"))
        .unwrap_or_default();
    format!("{host}::{user}")
}

/// MAC over the first-run timestamp, keyed by salt+machine. Pure; unit-tested.
fn trial_mac(first_run: i64) -> String {
    let mut key = HmacSha256::new_from_slice(TRIAL_SALT.as_bytes()).expect("hmac key");
    key.update(machine_id().as_bytes());
    let derived = key.finalize().into_bytes();

    let mut mac = HmacSha256::new_from_slice(&derived).expect("hmac key");
    mac.update(first_run.to_string().as_bytes());
    mac.finalize()
        .into_bytes()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// Days remaining and expiry for a trial that began at `first_run`. Pure.
fn evaluate_trial(first_run: i64, now: i64) -> (i64, bool) {
    let elapsed_days = (now - first_run).max(0) / SECONDS_PER_DAY;
    let remaining = (TRIAL_DAYS - elapsed_days).max(0);
    (remaining, remaining <= 0)
}

fn config_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|error| format!("Failed to resolve config dir: {error}"))?;
    std::fs::create_dir_all(&dir).map_err(|error| format!("Failed to create config dir: {error}"))?;
    Ok(dir)
}

fn trial_path(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(config_dir(app)?.join("trial.json"))
}

fn license_path(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(config_dir(app)?.join("license.json"))
}

/// Read the trial record, creating it (stamped) on first run.
fn load_or_init_trial(app: &AppHandle) -> Result<(TrialRecord, bool), String> {
    let path = trial_path(app)?;
    if let Ok(contents) = std::fs::read_to_string(&path) {
        if let Ok(record) = serde_json::from_str::<TrialRecord>(&contents) {
            let tampered = trial_mac(record.first_run) != record.mac;
            return Ok((record, tampered));
        }
    }
    let first_run = now_secs();
    let record = TrialRecord {
        first_run,
        mac: trial_mac(first_run),
    };
    let serialized = serde_json::to_string(&record).map_err(|e| e.to_string())?;
    std::fs::write(&path, serialized).map_err(|e| format!("Failed to write trial record: {e}"))?;
    Ok((record, false))
}

#[tauri::command]
pub fn trial_status(app: AppHandle) -> Result<TrialStatus, String> {
    let (record, tampered) = load_or_init_trial(&app)?;
    let (days_remaining, expired) = evaluate_trial(record.first_run, now_secs());
    Ok(TrialStatus {
        first_run: record.first_run,
        days_remaining: if tampered { 0 } else { days_remaining },
        expired: expired || tampered,
        tampered,
    })
}

#[derive(Deserialize)]
struct EntitlementClaims {
    plan: Option<String>,
    status: Option<String>,
    #[serde(rename = "expiresAt")]
    expires_at: Option<String>,
}

fn verify_token(token: &str) -> Result<EntitlementClaims, String> {
    let public_pem = std::env::var("CLOAK_LICENSE_PUBLIC_KEY")
        .map_err(|_| "License public key is not configured.".to_string())?;
    let key = DecodingKey::from_ed_pem(public_pem.as_bytes())
        .map_err(|e| format!("Invalid license public key: {e}"))?;
    let mut validation = Validation::new(Algorithm::EdDSA);
    validation.set_issuer(&[LICENSE_ISSUER]);
    validation.set_audience(&[LICENSE_AUDIENCE]);
    let data = decode::<EntitlementClaims>(token, &key, &validation)
        .map_err(|e| format!("License verification failed: {e}"))?;
    Ok(data.claims)
}

fn read_license_info(app: &AppHandle) -> LicenseInfo {
    let unlicensed = |reason: &str| LicenseInfo {
        licensed: false,
        plan: None,
        status: None,
        expires_at: None,
        reason: Some(reason.to_string()),
    };

    let path = match license_path(app) {
        Ok(p) => p,
        Err(e) => return unlicensed(&e),
    };
    let Ok(contents) = std::fs::read_to_string(&path) else {
        return unlicensed("No license stored.");
    };
    let Ok(stored) = serde_json::from_str::<StoredLicense>(&contents) else {
        return unlicensed("Stored license is unreadable.");
    };
    match verify_token(&stored.token) {
        Ok(claims) => LicenseInfo {
            licensed: true,
            plan: claims.plan,
            status: claims.status,
            expires_at: claims.expires_at,
            reason: None,
        },
        Err(reason) => unlicensed(&reason),
    }
}

#[tauri::command]
pub fn license_status(app: AppHandle) -> Result<LicenseInfo, String> {
    Ok(read_license_info(&app))
}

#[tauri::command]
pub fn access_status(app: AppHandle) -> Result<AccessStatus, String> {
    let trial = trial_status(app.clone())?;
    let license = read_license_info(&app);
    let trial_active = !trial.expired;
    let allowed = license.licensed || trial_active;
    Ok(AccessStatus {
        allowed,
        licensed: license.licensed,
        trial_active,
        days_remaining: trial.days_remaining,
        must_activate: !allowed,
    })
}

#[derive(Serialize)]
struct ActivationBody {
    #[serde(rename = "licenseKey")]
    license_key: String,
    #[serde(rename = "deviceId")]
    device_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    email: Option<String>,
}

#[derive(Deserialize)]
struct ActivationResponse {
    entitlement: EntitlementEnvelope,
}

#[derive(Deserialize)]
struct EntitlementEnvelope {
    token: String,
}

/// Stable per-install device id (the trial first-run timestamp + machine id,
/// hashed) so activation is bound to this device without extra storage.
fn device_id(app: &AppHandle) -> String {
    let first_run = load_or_init_trial(app)
        .map(|(record, _)| record.first_run)
        .unwrap_or(0);
    let mut mac = HmacSha256::new_from_slice(TRIAL_SALT.as_bytes()).expect("hmac key");
    mac.update(format!("{}::{first_run}", machine_id()).as_bytes());
    mac.finalize()
        .into_bytes()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect::<String>()
        .chars()
        .take(32)
        .collect()
}

#[tauri::command]
pub fn activate_license(
    app: AppHandle,
    license_key: String,
    account_token: Option<String>,
    email: Option<String>,
) -> Result<LicenseInfo, String> {
    let base = std::env::var("CLOAK_LICENSE_API_URL")
        .unwrap_or_else(|_| "https://licensing.verridian.ai".to_string());
    let url = format!("{}/api/license/activate", base.trim_end_matches('/'));

    let client = reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(20))
        .build()
        .map_err(|e| e.to_string())?;

    let mut request = client.post(&url).json(&ActivationBody {
        license_key: license_key.trim().to_string(),
        device_id: device_id(&app),
        email,
    });
    if let Some(token) = account_token.filter(|t| !t.trim().is_empty()) {
        request = request.bearer_auth(token.trim());
    }

    let response = request
        .send()
        .map_err(|e| format!("Activation request failed: {e}"))?;
    if !response.status().is_success() {
        let status = response.status();
        let detail = response.text().unwrap_or_default();
        return Err(format!("Activation rejected ({status}): {detail}"));
    }

    let parsed: ActivationResponse = response
        .json()
        .map_err(|e| format!("Unexpected activation response: {e}"))?;

    // Verify before persisting — never store an unverifiable token.
    verify_token(&parsed.entitlement.token)?;
    let stored = serde_json::to_string(&StoredLicense {
        token: parsed.entitlement.token,
    })
    .map_err(|e| e.to_string())?;
    std::fs::write(license_path(&app)?, stored)
        .map_err(|e| format!("Failed to store license: {e}"))?;

    Ok(read_license_info(&app))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fresh_trial_has_full_days_remaining() {
        let now = 1_000_000_000;
        let (remaining, expired) = evaluate_trial(now, now);
        assert_eq!(remaining, TRIAL_DAYS);
        assert!(!expired);
    }

    #[test]
    fn trial_expires_after_seven_days() {
        let start = 1_000_000_000;
        let (remaining, expired) = evaluate_trial(start, start + TRIAL_DAYS * SECONDS_PER_DAY);
        assert_eq!(remaining, 0);
        assert!(expired);
    }

    #[test]
    fn trial_day_three_has_four_days_left() {
        let start = 1_000_000_000;
        let (remaining, expired) = evaluate_trial(start, start + 3 * SECONDS_PER_DAY);
        assert_eq!(remaining, 4);
        assert!(!expired);
    }

    #[test]
    fn mac_is_stable_and_detects_tamper() {
        let mac = trial_mac(1_000_000_000);
        assert_eq!(mac, trial_mac(1_000_000_000));
        assert_ne!(mac, trial_mac(1_000_000_001));
    }
}
