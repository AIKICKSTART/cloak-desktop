//! Burn-protocol audit chain — bit-exact port of
//! `sidecar/app/services/audit_chain.py`.
//!
//! C9 invariant: every audit record's `chain_hash` is the SHA-256 of
//! the previous hash concatenated with the canonical JSON of the
//! record's payload (everything except `chain_hash` itself). Tampering
//! with any record content breaks the chain at that point and every
//! record after it.
//!
//! Canonicalisation:
//!   `serde_json::to_string` over `BTreeMap<String, String>` produces
//!   compact JSON with sorted keys — byte-equivalent to Python's
//!   `json.dumps(payload, sort_keys=True, separators=(",", ":"))`.
//!   This subset of RFC 8785 (JCS) is sufficient because audit
//!   payloads are ASCII string-only (event_id, session_id, ISO
//!   timestamp, hex digest, etc.).
//!
//! Out of scope here:
//!   - File I/O (Python writes JSONL to `data/burn_protocol.jsonl`).
//!   - Fernet encryption layer (audit_crypto.py — separate substory).
//!
//! The in-memory chain hash is the C9 gate; persistence is mechanical.

use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

/// 32 zero bytes rendered as 64 hex chars. Mirrors `_GENESIS_HASH` in
/// audit_chain.py — seeds the chain so the first real event's hash is
/// a pure function of (genesis, payload).
pub const GENESIS_HASH: &str =
    "0000000000000000000000000000000000000000000000000000000000000000";

/// Compute the chain hash for a record payload.
///
/// `payload` is everything in the record EXCEPT the `chain_hash` field
/// itself. Caller is responsible for sorting (BTreeMap takes care of
/// that here automatically).
pub fn compute_chain_hash(prev_hash: &str, payload: &BTreeMap<String, String>) -> String {
    let canonical = serde_json::to_string(payload)
        .expect("BTreeMap<String, String> serialises infallibly");
    let mut hasher = Sha256::new();
    hasher.update(prev_hash.as_bytes());
    hasher.update(canonical.as_bytes());
    to_lower_hex(&hasher.finalize())
}

/// Salted entity fingerprint — bit-exact port of the hashing in
/// `sidecar/app/services/audit.py::log_replacement`:
/// `SHA256(salt || value_utf8)`, lowercase hex.
///
/// The salt is per-chain random bytes (Python mints it via
/// `audit_chain.chain_salt()` and stores it next to the log file).
/// Salting keeps audit `entity_hash` values non-reversible for
/// low-entropy structured IDs (TFN/SSN/Medicare ≈ 1e9 search spaces).
pub fn salted_entity_hash(salt: &[u8], value: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(salt);
    hasher.update(value.as_bytes());
    to_lower_hex(&hasher.finalize())
}

/// Match Python `hashlib.sha256(...).hexdigest()` lowercase output.
fn to_lower_hex(bytes: &[u8]) -> String {
    let mut hex = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        hex.push_str(&format!("{byte:02x}"));
    }
    hex
}

/// Stateful chain. Tracks the previous chain hash so each `append`
/// produces a hash that depends on the entire prior chain.
///
/// Drop-in port of the in-memory parts of Python's `BurnProtocolLog`;
/// file/Fernet I/O is intentionally NOT included here.
pub struct BurnProtocolLog {
    prev_hash: String,
}

impl BurnProtocolLog {
    pub fn new() -> Self {
        Self {
            prev_hash: GENESIS_HASH.to_string(),
        }
    }

    /// Compute and remember the next chain hash for the given payload.
    /// Returns the new hash (also accessible via `current_hash`).
    pub fn append_payload(&mut self, payload: &BTreeMap<String, String>) -> String {
        let next = compute_chain_hash(&self.prev_hash, payload);
        self.prev_hash = next.clone();
        next
    }

    /// Most-recent chain hash (or genesis if no records have been
    /// appended yet).
    pub fn current_hash(&self) -> &str {
        &self.prev_hash
    }
}

impl Default for BurnProtocolLog {
    fn default() -> Self {
        Self::new()
    }
}

/// Re-validate a sequence of (payload, stored_hash) records against
/// the genesis seed. Returns `Ok(record_count)` on success or
/// `Err((bad_index, description))` describing the first divergence.
///
/// This mirrors the in-memory portion of Python's
/// `BurnProtocolLog.verify_chain`. Disk reading + decryption are out
/// of scope for this Rust port.
pub fn verify_chain(records: &[(BTreeMap<String, String>, String)]) -> Result<usize, (usize, String)> {
    let mut prev = GENESIS_HASH.to_string();
    for (index, (payload, stored)) in records.iter().enumerate() {
        let expected = compute_chain_hash(&prev, payload);
        if &expected != stored {
            return Err((
                index,
                format!(
                    "chain broken at record {index}: expected {}…, got {}…",
                    &expected[..16],
                    &stored.chars().take(16).collect::<String>()
                ),
            ));
        }
        prev = stored.clone();
    }
    Ok(records.len())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn payload(event_id: &str) -> BTreeMap<String, String> {
        let mut map = BTreeMap::new();
        map.insert("event_id".into(), event_id.into());
        map.insert("session_id".into(), "sess-test".into());
        map.insert("user_id".into(), "demo".into());
        map.insert("entity_type".into(), "PERSON".into());
        map.insert("entity_hash".into(), "deadbeef".into());
        map.insert("match_context".into(), "redacted".into());
        map.insert("severity".into(), "high".into());
        map.insert("created_at".into(), "2026-05-11T00:00:00+00:00".into());
        map
    }

    #[test]
    fn genesis_constant_is_64_zero_chars() {
        assert_eq!(GENESIS_HASH.len(), 64);
        assert!(GENESIS_HASH.chars().all(|c| c == '0'));
    }

    #[test]
    fn compute_chain_hash_is_deterministic() {
        let p = payload("evt-1");
        let h1 = compute_chain_hash(GENESIS_HASH, &p);
        let h2 = compute_chain_hash(GENESIS_HASH, &p);
        assert_eq!(h1, h2);
        assert_eq!(h1.len(), 64);
    }

    #[test]
    fn different_prev_hash_yields_different_hash() {
        let p = payload("evt-1");
        let h1 = compute_chain_hash(GENESIS_HASH, &p);
        let h2 = compute_chain_hash("ff".repeat(32).as_str(), &p);
        assert_ne!(h1, h2);
    }

    #[test]
    fn payload_field_change_breaks_hash() {
        let mut p1 = payload("evt-1");
        let mut p2 = p1.clone();
        p2.insert("severity".into(), "critical".into());
        let h1 = compute_chain_hash(GENESIS_HASH, &p1);
        let h2 = compute_chain_hash(GENESIS_HASH, &p2);
        assert_ne!(h1, h2);
        // Even a single-byte change in entity_hash breaks the chain.
        p1.insert("entity_hash".into(), "deadbeee".into());
        let h3 = compute_chain_hash(GENESIS_HASH, &p1);
        assert_ne!(h1, h3);
    }

    #[test]
    fn salted_entity_hash_differs_from_unsalted() {
        let salt = [0x01u8; 16];
        let salted = salted_entity_hash(&salt, "Alex Citizen");
        let unsalted = salted_entity_hash(&[], "Alex Citizen");
        assert_eq!(salted.len(), 64);
        assert_ne!(salted, unsalted);
        // Deterministic for the same (salt, value).
        assert_eq!(salted, salted_entity_hash(&salt, "Alex Citizen"));
        // Different salt -> different fingerprint.
        assert_ne!(salted, salted_entity_hash(&[0x02u8; 16], "Alex Citizen"));
    }

    #[test]
    fn burn_protocol_log_advances_state() {
        let mut log = BurnProtocolLog::new();
        assert_eq!(log.current_hash(), GENESIS_HASH);
        let h1 = log.append_payload(&payload("evt-1"));
        assert_eq!(log.current_hash(), h1);
        let h2 = log.append_payload(&payload("evt-2"));
        assert_ne!(h1, h2);
        assert_eq!(log.current_hash(), h2);
    }

    #[test]
    fn verify_chain_accepts_valid_sequence() {
        let mut log = BurnProtocolLog::new();
        let p1 = payload("evt-1");
        let h1 = log.append_payload(&p1);
        let p2 = payload("evt-2");
        let h2 = log.append_payload(&p2);
        let records = vec![(p1, h1), (p2, h2)];
        assert_eq!(verify_chain(&records), Ok(2));
    }

    #[test]
    fn verify_chain_rejects_tampered_payload() {
        let mut log = BurnProtocolLog::new();
        let p1 = payload("evt-1");
        let h1 = log.append_payload(&p1);
        let p2 = payload("evt-2");
        let h2 = log.append_payload(&p2);

        // Tamper the FIRST payload after-the-fact.
        let mut tampered_p1 = p1.clone();
        tampered_p1.insert("severity".into(), "critical".into());
        let result = verify_chain(&[(tampered_p1, h1.clone()), (p2, h2)]);
        assert!(matches!(result, Err((0, _))));
    }
}
