//! Bring-your-own-key secret storage backed by the OS keychain (Windows
//! Credential Manager / macOS Keychain / Secret Service).
//!
//! Keys never round-trip to the frontend: the UI can store, clear, and check
//! *presence* only. The plaintext key is read in-process at launch time and
//! injected into the proxy/sidecar environment. It is never written to a
//! config file or log (the telemetry sanitiser also strips secrets).
//!
//! BYOK only changes *which model* runs — raw document values still never
//! reach any model; the sidecar trust boundary is unchanged.

use keyring::Entry;

const SERVICE: &str = "ai.verridian.cloak";

fn entry(provider: &str) -> Result<Entry, String> {
    let provider = provider.trim();
    if provider.is_empty() {
        return Err("Provider name is empty.".to_string());
    }
    Entry::new(SERVICE, provider).map_err(|error| error.to_string())
}

#[tauri::command]
pub fn set_provider_key(provider: String, key: String) -> Result<(), String> {
    let key = key.trim();
    if key.is_empty() {
        return Err("API key is empty.".to_string());
    }
    entry(&provider)?
        .set_password(key)
        .map_err(|error| error.to_string())
}

#[tauri::command]
pub fn clear_provider_key(provider: String) -> Result<(), String> {
    match entry(&provider)?.delete_credential() {
        Ok(()) => Ok(()),
        Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}

/// Presence check only — never returns the secret value to the caller/UI.
#[tauri::command]
pub fn has_provider_key(provider: String) -> Result<bool, String> {
    match entry(&provider)?.get_password() {
        Ok(_) => Ok(true),
        Err(keyring::Error::NoEntry) => Ok(false),
        Err(error) => Err(error.to_string()),
    }
}

/// In-process read used at launch time to inject the key into a child
/// process environment. Returns `None` if unset or unreadable.
pub fn provider_key(provider: &str) -> Option<String> {
    Entry::new(SERVICE, provider).ok()?.get_password().ok()
}
