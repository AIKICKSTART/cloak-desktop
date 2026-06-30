// Parity test for the R2c Restorer port (UltraPlan v0.2.0, AC-9 / AC-10).
//
// Loads `tests/fixtures/restorer_vectors.json` — a set of streaming
// restoration cases captured from running Python's `Restorer` end-to-
// end — and asserts that the Rust port produces the same final
// restored output for each.

use cloak_desktop_lib::pii_core::restorer::Restorer;
use serde::Deserialize;
use std::collections::BTreeMap;
use std::fs;
use std::path::PathBuf;

#[derive(Debug, Deserialize)]
struct Vector {
    name: String,
    placeholder_map: BTreeMap<String, String>,
    synthetic_map: BTreeMap<String, String>,
    chunks: Vec<String>,
    expected: String,
}

fn fixtures_path() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("restorer_vectors.json")
}

fn load_vectors() -> Vec<Vector> {
    let raw =
        fs::read_to_string(fixtures_path()).expect("restorer_vectors.json present");
    serde_json::from_str(&raw).expect("restorer_vectors.json parses")
}

#[test]
fn rust_restorer_matches_python_for_each_streaming_case() {
    let vectors = load_vectors();
    assert!(
        !vectors.is_empty(),
        "fixture should contain at least one case"
    );

    for vector in vectors {
        let mut restorer =
            Restorer::new(vector.placeholder_map.clone(), vector.synthetic_map.clone());
        let mut produced = String::new();
        for chunk in &vector.chunks {
            produced.push_str(&restorer.feed(chunk));
        }
        produced.push_str(&restorer.flush());
        assert_eq!(
            produced, vector.expected,
            "case {} mismatch\nrust:   {produced:?}\npython: {:?}",
            vector.name, vector.expected
        );
    }
}
