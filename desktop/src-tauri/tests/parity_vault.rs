// Parity test for the R2b Rust MappingVault port (UltraPlan v0.2.0).
//
// Loads `tests/fixtures/vault_test_vectors.json` — Python-generated
// AES-GCM seal blobs with fixed nonces — and asserts:
//
//   1. Rust unseals every Python-sealed blob to the original mapping
//      (Python → Rust direction).
//   2. Rust seal-with-nonce, given the same master + session_id +
//      nonce + plaintext, produces a byte-identical blob
//      (Rust → Python direction).
//
// Both directions together prove HKDF-SHA256, AES-256-GCM, and the
// JSON plaintext format are bit-exact across runtimes — the C8
// MappingVault invariant the Phase J quality gate enforces.
//
// Fixture provenance: regenerate by running the Python script
// embedded in the R2b commit message.

use cloak_desktop_lib::pii_core::vault::{Vault, VaultError};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;

#[derive(Debug, Deserialize)]
struct Vector {
    name: String,
    mapping: BTreeMap<String, String>,
    session_id: String,
    nonce_hex: String,
    master_key: String,
    blob_hex: String,
}

fn fixtures_path() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("vault_test_vectors.json")
}

fn load_vectors() -> Vec<Vector> {
    let raw = fs::read_to_string(fixtures_path())
        .expect("vault_test_vectors.json present");
    serde_json::from_str(&raw).expect("vault_test_vectors.json parses")
}

fn decode_hex(hex_str: &str) -> Vec<u8> {
    (0..hex_str.len())
        .step_by(2)
        .map(|index| {
            u8::from_str_radix(&hex_str[index..index + 2], 16)
                .expect("test vector hex decodes")
        })
        .collect()
}

/// Env vars are process-global; serialise tests that mutate
/// `SECURITY_VAULT_MASTER_KEY` so concurrent test threads don't race.
static ENV_LOCK: Mutex<()> = Mutex::new(());

struct EnvGuard {
    prior: Option<String>,
}

impl EnvGuard {
    fn set(value: &str) -> Self {
        let prior = env::var("SECURITY_VAULT_MASTER_KEY").ok();
        // SAFETY: ENV_LOCK serialises mutators; cargo's other test
        // threads still read this env, but they read a value the
        // current vector explicitly set. The legacy alias is also
        // cleared so `_master()` resolution is deterministic.
        unsafe {
            env::set_var("SECURITY_VAULT_MASTER_KEY", value);
            env::remove_var("VAULT_MASTER_KEY");
        }
        Self { prior }
    }
}

impl Drop for EnvGuard {
    fn drop(&mut self) {
        unsafe {
            match &self.prior {
                Some(value) => env::set_var("SECURITY_VAULT_MASTER_KEY", value),
                None => env::remove_var("SECURITY_VAULT_MASTER_KEY"),
            }
        }
    }
}

#[test]
fn rust_unseals_every_python_blob_to_original_mapping() {
    let vectors = load_vectors();
    let _lock = ENV_LOCK.lock().expect("env lock");
    let vault = Vault;
    for vector in vectors {
        let _guard = EnvGuard::set(&vector.master_key);
        let blob = decode_hex(&vector.blob_hex);
        let recovered = vault.unseal(&blob, &vector.session_id).unwrap_or_else(|error| {
            panic!("unseal failed for vector {}: {error:?}", vector.name)
        });
        assert_eq!(
            recovered, vector.mapping,
            "mapping mismatch for vector {}",
            vector.name
        );
    }
}

#[test]
fn rust_seal_with_python_nonce_produces_python_blob_byte_for_byte() {
    let vectors = load_vectors();
    let _lock = ENV_LOCK.lock().expect("env lock");
    let vault = Vault;
    for vector in vectors {
        let _guard = EnvGuard::set(&vector.master_key);
        let nonce_bytes = decode_hex(&vector.nonce_hex);
        assert_eq!(
            nonce_bytes.len(),
            12,
            "nonce length wrong for vector {}",
            vector.name
        );
        let mut nonce = [0u8; 12];
        nonce.copy_from_slice(&nonce_bytes);

        let blob = vault
            .seal_with_nonce(&vector.mapping, &vector.session_id, &nonce)
            .unwrap_or_else(|error| panic!("seal failed for {}: {error:?}", vector.name));
        let expected = decode_hex(&vector.blob_hex);
        assert_eq!(
            blob, expected,
            "byte mismatch for vector {}\nrust:   {}\npython: {}",
            vector.name,
            hex_dump(&blob),
            vector.blob_hex
        );
    }
}

#[test]
fn unseal_with_wrong_master_returns_tampered() {
    let vectors = load_vectors();
    let vector = vectors
        .iter()
        .find(|v| v.name == "single")
        .expect("single vector present");
    let blob = decode_hex(&vector.blob_hex);

    let _lock = ENV_LOCK.lock().expect("env lock");
    let _guard = EnvGuard::set("a-different-master-entirely");
    let vault = Vault;
    let result = vault.unseal(&blob, &vector.session_id);
    assert!(matches!(result, Err(VaultError::Tampered)));
}

#[test]
fn unseal_with_wrong_session_id_returns_tampered() {
    let vectors = load_vectors();
    let vector = vectors
        .iter()
        .find(|v| v.name == "single")
        .expect("single vector present");
    let blob = decode_hex(&vector.blob_hex);

    let _lock = ENV_LOCK.lock().expect("env lock");
    let _guard = EnvGuard::set(&vector.master_key);
    let vault = Vault;
    let result = vault.unseal(&blob, "session-not-the-real-one");
    assert!(matches!(result, Err(VaultError::Tampered)));
}

fn hex_dump(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}
