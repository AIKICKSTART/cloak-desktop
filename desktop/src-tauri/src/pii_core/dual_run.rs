//! Dual-run diff harness for the Rust pii_core port.
//!
//! In `CLOAK_CORE=dual` mode, the desktop shell runs the Rust port in
//! parallel with the Python sidecar's output and compares results.
//! Divergences become Sentry breadcrumbs (sanitised per ADR-0008) so
//! we can spot regressions in production without forcing a switch.
//!
//! v0.2.0 implements the harness for the AU PC-1 regex layer
//! (`regex_au`). Other layers light up as Rust ports of `phi_map`,
//! replacer, etc. land their runtime entry points.
//!
//! ## What goes in the diff?
//!
//! For every detection emitted by either side, we record:
//!
//! - `python_only` — present in Python output, missing from Rust.
//! - `rust_only` — present in Rust output, missing from Python.
//! - `score_drift` — same (start, end, source) on both sides but the
//!   score differs by more than `SCORE_TOLERANCE`.
//!
//! Empty in all three categories ⇒ parity holds for this input.
//!
//! ## Trust boundary
//!
//! `Detection` carries the matched substring. Diff structures must
//! NOT cross the trust boundary as-is — the desktop shell strips
//! `text` before forwarding to Sentry. The harness itself returns the
//! diff so the caller can inspect it locally; emission is the
//! caller's responsibility.

use crate::pii_core::regex_au::Detection;

/// Score-difference tolerance for the float-comparison step. Same as
/// `parity_au_pc1.rs` — well below the 0.4 Presidio floor and the
/// policy thresholds that drive UI rendering.
pub const SCORE_TOLERANCE: f64 = 1e-9;

/// Diff between two parallel detector runs.
#[derive(Debug, Default, Clone, PartialEq)]
pub struct DetectionDiff {
    pub python_only: Vec<Detection>,
    pub rust_only: Vec<Detection>,
    pub score_drift: Vec<ScoreDrift>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ScoreDrift {
    pub start: usize,
    pub end: usize,
    pub source: String,
    pub python_score: f64,
    pub rust_score: f64,
}

impl DetectionDiff {
    /// True when every category is empty — the two runtimes agree.
    pub fn is_clean(&self) -> bool {
        self.python_only.is_empty() && self.rust_only.is_empty() && self.score_drift.is_empty()
    }

    /// Total divergence count across all categories.
    pub fn total(&self) -> usize {
        self.python_only.len() + self.rust_only.len() + self.score_drift.len()
    }
}

/// Compare two detection lists side-by-side. Detections are matched
/// by `(start, end, source)` — the same key the parity test sorts on.
///
/// Floats compare with absolute tolerance `SCORE_TOLERANCE`; anything
/// beyond is recorded as `score_drift` even if both sides agree on
/// the rest of the fields.
pub fn diff_detections(python: &[Detection], rust: &[Detection]) -> DetectionDiff {
    let mut diff = DetectionDiff::default();

    let python_keyed: std::collections::BTreeMap<DetectionKey, &Detection> = python
        .iter()
        .map(|detection| (DetectionKey::of(detection), detection))
        .collect();
    let rust_keyed: std::collections::BTreeMap<DetectionKey, &Detection> = rust
        .iter()
        .map(|detection| (DetectionKey::of(detection), detection))
        .collect();

    for (key, py_item) in &python_keyed {
        match rust_keyed.get(key) {
            None => diff.python_only.push((*py_item).clone()),
            Some(rust_item) => {
                if (py_item.score - rust_item.score).abs() > SCORE_TOLERANCE {
                    diff.score_drift.push(ScoreDrift {
                        start: py_item.start,
                        end: py_item.end,
                        source: py_item.source.clone(),
                        python_score: py_item.score,
                        rust_score: rust_item.score,
                    });
                }
            }
        }
    }
    for (key, rust_item) in &rust_keyed {
        if !python_keyed.contains_key(key) {
            diff.rust_only.push((*rust_item).clone());
        }
    }

    diff
}

/// Strip the matched-substring out of a detection list before the
/// caller forwards it to telemetry. `text` and `source` from the
/// underlying input are kept locally; what crosses the trust
/// boundary is only the (start, end, entity_type, source, score)
/// shape — no original-document substrings.
pub fn redact_for_telemetry(detections: &[Detection]) -> Vec<Detection> {
    detections
        .iter()
        .map(|detection| Detection {
            start: detection.start,
            end: detection.end,
            entity_type: detection.entity_type.clone(),
            score: detection.score,
            text: String::new(),
            source: detection.source.clone(),
        })
        .collect()
}

#[derive(Debug, Clone, Eq, PartialEq, PartialOrd, Ord)]
struct DetectionKey {
    start: usize,
    end: usize,
    source: String,
}

impl DetectionKey {
    fn of(detection: &Detection) -> Self {
        Self {
            start: detection.start,
            end: detection.end,
            source: detection.source.clone(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make(start: usize, end: usize, source: &str, score: f64, text: &str) -> Detection {
        Detection {
            start,
            end,
            entity_type: "test".into(),
            score,
            text: text.into(),
            source: source.into(),
        }
    }

    #[test]
    fn identical_lists_produce_clean_diff() {
        let py = vec![
            make(0, 5, "regex:AU_TFN", 0.95, "12345"),
            make(10, 15, "regex:AU_ABN", 0.9, "67890"),
        ];
        let rust = py.clone();
        let diff = diff_detections(&py, &rust);
        assert!(diff.is_clean());
        assert_eq!(diff.total(), 0);
    }

    #[test]
    fn python_only_detection_recorded() {
        let py = vec![make(0, 5, "regex:AU_TFN", 0.95, "12345")];
        let rust: Vec<Detection> = Vec::new();
        let diff = diff_detections(&py, &rust);
        assert_eq!(diff.python_only.len(), 1);
        assert_eq!(diff.rust_only.len(), 0);
        assert_eq!(diff.score_drift.len(), 0);
    }

    #[test]
    fn rust_only_detection_recorded() {
        let py: Vec<Detection> = Vec::new();
        let rust = vec![make(0, 5, "regex:AU_TFN", 0.95, "12345")];
        let diff = diff_detections(&py, &rust);
        assert_eq!(diff.python_only.len(), 0);
        assert_eq!(diff.rust_only.len(), 1);
        assert_eq!(diff.score_drift.len(), 0);
    }

    #[test]
    fn score_drift_beyond_tolerance_recorded() {
        let py = vec![make(0, 5, "regex:AU_TFN", 0.95, "12345")];
        let rust = vec![make(0, 5, "regex:AU_TFN", 0.94, "12345")];
        let diff = diff_detections(&py, &rust);
        assert_eq!(diff.score_drift.len(), 1);
        assert!(diff.python_only.is_empty());
        assert!(diff.rust_only.is_empty());
    }

    #[test]
    fn score_drift_within_tolerance_clean() {
        let py = vec![make(0, 5, "regex:AU_TFN", 0.95, "12345")];
        let rust = vec![make(0, 5, "regex:AU_TFN", 0.95 + 1e-12, "12345")];
        let diff = diff_detections(&py, &rust);
        assert!(diff.is_clean());
    }

    #[test]
    fn redact_for_telemetry_clears_text_field() {
        let detections = vec![make(0, 5, "regex:AU_TFN", 0.95, "raw-pii-data")];
        let safe = redact_for_telemetry(&detections);
        assert_eq!(safe[0].text, "");
        assert_eq!(safe[0].source, "regex:AU_TFN");
        assert_eq!(safe[0].start, 0);
        assert_eq!(safe[0].end, 5);
    }

    #[test]
    fn diff_total_sums_three_categories() {
        let py = vec![
            make(0, 5, "regex:AU_TFN", 0.95, ""),
            make(10, 15, "regex:AU_ABN", 0.9, ""),
            make(20, 25, "regex:AU_ACN", 0.9, ""),
        ];
        let rust = vec![
            make(0, 5, "regex:AU_TFN", 0.40, ""),     // score drift
            make(20, 25, "regex:AU_ACN", 0.9, ""),    // match
            make(30, 35, "regex:AU_PHONE", 0.85, ""), // rust-only
        ];
        let diff = diff_detections(&py, &rust);
        // Python-only: AU_ABN
        assert_eq!(diff.python_only.len(), 1);
        // Rust-only: AU_PHONE
        assert_eq!(diff.rust_only.len(), 1);
        // Score drift: AU_TFN
        assert_eq!(diff.score_drift.len(), 1);
        assert_eq!(diff.total(), 3);
    }
}
