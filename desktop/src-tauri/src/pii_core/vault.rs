//! Encrypted mapping vault — bit-exact port of
//! `sidecar/app/services/mapping_vault.py`.
//!
//! Seals the session's `placeholder_to_synthetic` and
//! `value_to_placeholder` dicts as AEAD ciphertext. Each session has
//! its own derived key; the master is read from
//! `SECURITY_VAULT_MASTER_KEY` (with `VAULT_MASTER_KEY` legacy alias),
//! falling back to the documented demo string only when neither is set.
//!
//! Crypto stack:
//! - HKDF-SHA256 with `session_id` as salt + `b"mapping-vault-v1"` info
//! - AES-256-GCM with a fresh 12-byte random nonce per seal
//! - blob layout: `nonce (12 B) || ciphertext + tag`
//!
//! Bit-exactness with Python:
//! - HKDF and AES-GCM are spec'd primitives (RFC 5869, NIST SP 800-38D);
//!   RustCrypto and Python `cryptography` produce identical bytes given
//!   identical inputs.
//! - JSON plaintext format mirrors Python's
//!   `json.dumps(mapping, ensure_ascii=False, sort_keys=True)`:
//!   keys sorted, separators `", "` and `": "`. Tested via
//!   `tests/parity_vault.rs`.
//!
//! Memory hygiene:
//! - Both the master bytes and the per-session derived key are wrapped
//!   in `Zeroizing` so they get cleared on drop.

use aes_gcm::aead::{Aead, KeyInit};
use aes_gcm::{Aes256Gcm, Nonce};
use hkdf::Hkdf;
use sha2::Sha256;
use std::collections::BTreeMap;
use thiserror::Error;
use zeroize::Zeroizing;

const NONCE_BYTES: usize = 12;
const KEY_BYTES: usize = 32;
const HKDF_INFO: &[u8] = b"mapping-vault-v1";
const DEMO_MASTER: &str = "demo-ephemeral-key-change-me-in-prod";

/// Raised whenever a seal blob fails to open. Mirrors the Python
/// `VaultTamper`: callers should not branch on the underlying
/// cryptographic failure mode.
#[derive(Debug, Error)]
pub enum VaultError {
    #[error("blob shorter than nonce + tag envelope")]
    Truncated,
    #[error("authentication failed")]
    Tampered,
    #[error("plaintext was not valid utf-8 JSON: {0}")]
    BadPlaintext(String),
}

/// Read the vault master key from env; fall back to the documented
/// demo string when no env override is present. Mirrors `_master()` in
/// mapping_vault.py exactly.
pub fn master_key() -> Zeroizing<Vec<u8>> {
    let value = std::env::var("SECURITY_VAULT_MASTER_KEY")
        .or_else(|_| std::env::var("VAULT_MASTER_KEY"))
        .unwrap_or_else(|_| DEMO_MASTER.to_string());
    Zeroizing::new(value.into_bytes())
}

/// HKDF-SHA256 derivation. `session_id` is the salt; `HKDF_INFO` is the
/// context label that prevents this KDF output from colliding with
/// any other vault.
pub fn derive_key(session_id: &str) -> Zeroizing<[u8; KEY_BYTES]> {
    let master = master_key();
    let hkdf = Hkdf::<Sha256>::new(Some(session_id.as_bytes()), &master);
    let mut out = Zeroizing::new([0u8; KEY_BYTES]);
    hkdf.expand(HKDF_INFO, out.as_mut())
        .expect("HKDF-SHA256 32-byte output never fails");
    out
}

/// Stateless AEAD wrapper. Construction is a no-op; all crypto is
/// driven by `master_key()` + `session_id`.
#[derive(Default, Clone, Copy)]
pub struct Vault;

impl Vault {
    /// Seal `mapping` for `session_id`. Generates a fresh 12-byte
    /// random nonce. Returns `nonce || ciphertext+tag`.
    pub fn seal(
        &self,
        mapping: &BTreeMap<String, String>,
        session_id: &str,
    ) -> Result<Vec<u8>, VaultError> {
        let mut nonce_bytes = [0u8; NONCE_BYTES];
        getrandom::fill(&mut nonce_bytes).expect(
            "getrandom failed; refusing to seal vault with a predictable nonce. \
             See docs/adr/0009-token-panic-policy.md.",
        );
        self.seal_with_nonce(mapping, session_id, &nonce_bytes)
    }

    /// Seal with a caller-supplied nonce. Test-only entry point used by
    /// the parity fixture — production callers must use `seal`. Marked
    /// `pub` rather than `pub(crate)` so integration tests can reach it.
    ///
    /// SECURITY: reusing a `(key, nonce)` pair under AES-GCM breaks
    /// confidentiality and integrity. Tests must pass a unique nonce.
    pub fn seal_with_nonce(
        &self,
        mapping: &BTreeMap<String, String>,
        session_id: &str,
        nonce_bytes: &[u8; NONCE_BYTES],
    ) -> Result<Vec<u8>, VaultError> {
        let key = derive_key(session_id);
        let cipher = Aes256Gcm::new_from_slice(key.as_ref())
            .expect("AES-256-GCM accepts 32-byte keys");
        let nonce = Nonce::from_slice(nonce_bytes);
        let plaintext = python_compatible_dumps(mapping);
        let ciphertext = cipher
            .encrypt(nonce, plaintext.as_bytes())
            .map_err(|_| VaultError::Tampered)?;
        let mut blob = Vec::with_capacity(NONCE_BYTES + ciphertext.len());
        blob.extend_from_slice(nonce_bytes);
        blob.extend_from_slice(&ciphertext);
        Ok(blob)
    }

    /// Unseal a blob for `session_id`. Any wrong-master / wrong-session
    /// / tamper / truncation collapses to `VaultError`.
    pub fn unseal(
        &self,
        blob: &[u8],
        session_id: &str,
    ) -> Result<BTreeMap<String, String>, VaultError> {
        if blob.len() <= NONCE_BYTES {
            return Err(VaultError::Truncated);
        }
        let key = derive_key(session_id);
        let cipher = Aes256Gcm::new_from_slice(key.as_ref())
            .expect("AES-256-GCM accepts 32-byte keys");
        let (nonce_bytes, ciphertext) = blob.split_at(NONCE_BYTES);
        let nonce = Nonce::from_slice(nonce_bytes);
        let plaintext = cipher
            .decrypt(nonce, ciphertext)
            .map_err(|_| VaultError::Tampered)?;
        let plaintext_str = std::str::from_utf8(&plaintext)
            .map_err(|error| VaultError::BadPlaintext(error.to_string()))?;
        let map: BTreeMap<String, String> = serde_json::from_str(plaintext_str)
            .map_err(|error| VaultError::BadPlaintext(error.to_string()))?;
        Ok(map)
    }
}

/// Match Python's `json.dumps(mapping, ensure_ascii=False, sort_keys=True)`
/// output byte-for-byte.
///
/// Python defaults: `separators=(", ", ": ")`, `ensure_ascii=False` keeps
/// non-ASCII characters as-is rather than escaping. `sort_keys=True`
/// orders keys lexicographically — `BTreeMap` does this for us.
fn python_compatible_dumps(map: &BTreeMap<String, String>) -> String {
    let mut out = String::from("{");
    let mut first = true;
    for (key, value) in map {
        if !first {
            out.push_str(", ");
        }
        first = false;
        out.push_str(&json_escape(key));
        out.push_str(": ");
        out.push_str(&json_escape(value));
    }
    out.push('}');
    out
}

/// JSON-string-encode using serde_json's escaping rules. Python's
/// `json.dumps(s, ensure_ascii=False)` matches serde_json's default
/// String serialisation: same control-char escaping, same handling of
/// `\\`, `"`, `\b`, `\f`, `\n`, `\r`, `\t`, and identical pass-through
/// for non-ASCII. The narrower string-only path keeps us out of the
/// integer/float formatting differences between the two languages.
fn json_escape(value: &str) -> String {
    serde_json::to_string(value).expect("string serialisation never fails")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn empty_map() -> BTreeMap<String, String> {
        BTreeMap::new()
    }

    fn sample_map() -> BTreeMap<String, String> {
        let mut map = BTreeMap::new();
        map.insert("{{PERSON_1}}".to_string(), "Sam Reed".to_string());
        map.insert("{{ORG_1}}".to_string(), "Atlas Co".to_string());
        map
    }

    #[test]
    fn dumps_sorted_with_python_separators() {
        let map = sample_map();
        // Sorted: ORG_1 before PERSON_1.
        let expected = r#"{"{{ORG_1}}": "Atlas Co", "{{PERSON_1}}": "Sam Reed"}"#;
        assert_eq!(python_compatible_dumps(&map), expected);
    }

    #[test]
    fn dumps_empty_map_to_braces() {
        assert_eq!(python_compatible_dumps(&empty_map()), "{}");
    }

    #[test]
    fn round_trip_seal_unseal_recovers_input() {
        let vault = Vault;
        let map = sample_map();
        let blob = vault.seal(&map, "session-abc").expect("seal ok");
        let recovered = vault.unseal(&blob, "session-abc").expect("unseal ok");
        assert_eq!(recovered, map);
    }

    #[test]
    fn unseal_with_wrong_session_id_returns_tamper() {
        let vault = Vault;
        let map = sample_map();
        let blob = vault.seal(&map, "session-abc").expect("seal ok");
        let result = vault.unseal(&blob, "session-xyz");
        assert!(matches!(result, Err(VaultError::Tampered)));
    }

    #[test]
    fn truncated_blob_returns_truncated_error() {
        let vault = Vault;
        let result = vault.unseal(&[0u8; 4], "session-abc");
        assert!(matches!(result, Err(VaultError::Truncated)));
    }

    #[test]
    fn empty_mapping_round_trips() {
        let vault = Vault;
        let map = empty_map();
        let blob = vault.seal(&map, "session-empty").expect("seal ok");
        let recovered = vault.unseal(&blob, "session-empty").expect("unseal ok");
        assert!(recovered.is_empty());
    }

    #[test]
    fn derive_key_is_deterministic_for_same_session_id() {
        // No env mutation here — `derive_key` is deterministic given
        // whatever master `master_key()` resolves to in this process.
        // Cross-runtime parity (against Python with a known master) is
        // covered by tests/parity_vault.rs, which holds the ENV_LOCK.
        let key1 = derive_key("session-abc");
        let key2 = derive_key("session-abc");
        let key3 = derive_key("session-different");
        assert_eq!(key1.as_ref(), key2.as_ref());
        assert_ne!(key1.as_ref(), key3.as_ref());
    }

    #[test]
    fn seal_with_fixed_nonce_is_deterministic() {
        let vault = Vault;
        let map = sample_map();
        let nonce = [0xAA; NONCE_BYTES];
        let blob1 = vault
            .seal_with_nonce(&map, "session-abc", &nonce)
            .expect("seal ok");
        let blob2 = vault
            .seal_with_nonce(&map, "session-abc", &nonce)
            .expect("seal ok");
        assert_eq!(blob1, blob2);
        // First 12 bytes are the nonce verbatim.
        assert_eq!(&blob1[..NONCE_BYTES], &nonce);
    }
}
