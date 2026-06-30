// End-to-end exercise of the dual-run harness against the AU PC-1
// detector port (UltraPlan v0.2.0 R2d).
//
// Loads the same `au_pc1_input.txt` + `au_pc1_expected.json` fixtures
// the parity test uses, runs Rust regex_au alongside the
// Python-generated golden, and asserts the diff is clean. This is the
// "production-shape" runtime check that complements the
// implementation-side parity test.
//
// When the parity test fails, this fails. When this fails but parity
// passes, the dual-run harness or the redaction step has regressed.

use cloak_desktop_lib::pii_core::dual_run::{
    diff_detections, redact_for_telemetry, DetectionDiff,
};
use cloak_desktop_lib::pii_core::regex_au::{regex_detections_au, Detection};
use serde::Deserialize;
use std::fs;
use std::path::PathBuf;

#[derive(Debug, Deserialize)]
struct GoldenDetection {
    start: usize,
    end: usize,
    entity_type: String,
    score: f64,
    text: String,
    source: String,
}

impl From<GoldenDetection> for Detection {
    fn from(value: GoldenDetection) -> Self {
        Self {
            start: value.start,
            end: value.end,
            entity_type: value.entity_type,
            score: value.score,
            text: value.text,
            source: value.source,
        }
    }
}

fn fixtures_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
}

fn load_input() -> String {
    fs::read_to_string(fixtures_dir().join("au_pc1_input.txt"))
        .expect("au_pc1_input.txt present")
}

fn load_python_detections() -> Vec<Detection> {
    let raw = fs::read_to_string(fixtures_dir().join("au_pc1_expected.json"))
        .expect("au_pc1_expected.json present");
    let parsed: Vec<GoldenDetection> =
        serde_json::from_str(&raw).expect("expected.json parses");
    parsed.into_iter().map(Into::into).collect()
}

#[test]
fn dual_run_diff_is_clean_against_python_fixture() {
    let input = load_input();
    let python = load_python_detections();
    let rust = regex_detections_au(&input);
    let diff = diff_detections(&python, &rust);
    assert!(
        diff.is_clean(),
        "dual-run diverged: {} python_only, {} rust_only, {} score_drift",
        diff.python_only.len(),
        diff.rust_only.len(),
        diff.score_drift.len()
    );
}

#[test]
fn redacted_telemetry_payload_carries_no_text() {
    let rust = regex_detections_au(&load_input());
    assert!(!rust.is_empty(), "fixture should produce detections");
    let safe = redact_for_telemetry(&rust);
    assert_eq!(safe.len(), rust.len());
    for detection in &safe {
        assert!(
            detection.text.is_empty(),
            "redacted telemetry must not carry the matched substring"
        );
    }
}

#[test]
fn diff_default_is_clean() {
    let diff = DetectionDiff::default();
    assert!(diff.is_clean());
    assert_eq!(diff.total(), 0);
}
