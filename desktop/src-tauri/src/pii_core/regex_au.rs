//! Bit-exact Rust port of the AU subset of
//! `sidecar/app/services/regex_layer.regex_detections()`.
//!
//! Scope (UltraPlan v0.2.0 R2a):
//!   AU_TFN, AU_ABN, AU_ACN, AU_MEDICARE,
//!   AU_DRIVERS_LICENSE, AU_PASSPORT,
//!   AU_PHONE, AU_MOBILE, AU_FREECALL.
//!
//! Output shape mirrors the Python `Detection` dict:
//!   { start, end, entity_type, score, text, source }
//!
//! Three of the phone patterns use Python's `(?<!\w)` negative
//! lookbehind, which the standard `regex` crate does not support. We
//! implement that constraint via a post-filter (`is_word_byte_left`)
//! rather than pulling in `fancy-regex`.
//!
//! Pattern compilation is one-time per process via `once_cell::Lazy`
//! to keep hot-path cost minimal.

use once_cell::sync::Lazy;
use regex::Regex;
use serde::{Deserialize, Serialize};

use crate::pii_core::checksum::{check_abn, check_acn, check_medicare, check_tfn};

/// One detection record. Shape matches the Python output dict exactly
/// so JSON serialisation round-trips bit-identical for the parity test.
///
/// `score` is a regular `f64`; treat it as opaque-up-to-1e-12.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Detection {
    pub start: usize,
    pub end: usize,
    pub entity_type: String,
    pub score: f64,
    pub text: String,
    pub source: String,
}

const AU_TFN_BASE_SCORE: f64 = 0.95;
const AU_ABN_BASE_SCORE: f64 = 0.9;
const AU_ACN_BASE_SCORE: f64 = 0.9;
const AU_MEDICARE_BASE_SCORE: f64 = 0.9;
const AU_DRIVERS_LICENSE_SCORE: f64 = 0.85;
const AU_PASSPORT_SCORE: f64 = 0.9;
const AU_PHONE_SCORE: f64 = 0.85;
const AU_MOBILE_SCORE: f64 = 0.9;
const AU_FREECALL_SCORE: f64 = 0.85;

/// Run all 9 AU L1 patterns against `text` and return raw detections.
/// Bit-exact mirror of Python's `regex_detections()` filtered to
/// `regex:AU_*` source prefixes.
pub fn regex_detections_au(text: &str) -> Vec<Detection> {
    if text.is_empty() {
        return Vec::new();
    }
    let mut out: Vec<Detection> = Vec::new();
    detect_tfn(text, &mut out);
    detect_abn(text, &mut out);
    detect_acn(text, &mut out);
    detect_medicare(text, &mut out);
    detect_drivers_license(text, &mut out);
    detect_passport(text, &mut out);
    detect_phone(text, &mut out);
    detect_mobile(text, &mut out);
    detect_freecall(text, &mut out);
    out
}

// --- AU_TFN ----------------------------------------------------------------

static TFN_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)(?:(?:TFN|tax\s*file\s*(?:number|no\.?|\#)|tax\s*(?:number|no\.?))\s*(?:no\.?|number|\#)?\s*(?:is\s+)?[:.]?\s*)(\d{3}\s?\d{3}\s?\d{3})\b",
    )
    .expect("AU_TFN pattern compiles")
});

fn detect_tfn(text: &str, out: &mut Vec<Detection>) {
    for caps in TFN_RE.captures_iter(text) {
        let group = caps.get(1).expect("AU_TFN capture group 1 always present");
        let value = group.as_str();
        let multiplier = check_tfn(value).multiplier;
        out.push(Detection {
            start: group.start(),
            end: group.end(),
            entity_type: "tax_id".into(),
            score: AU_TFN_BASE_SCORE * multiplier,
            text: value.to_string(),
            source: "regex:AU_TFN".into(),
        });
    }
}

// --- AU_ABN ----------------------------------------------------------------

static ABN_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)(?:(?:ABN|australian\s+business\s*(?:number|no\.?)|business\s+(?:number|no\.?|registration))\s*(?:no\.?|number|\#)?\s*[:.]?\s*)(\d{2}\s?\d{3}\s?\d{3}\s?\d{3})\b",
    )
    .expect("AU_ABN pattern compiles")
});

fn detect_abn(text: &str, out: &mut Vec<Detection>) {
    for caps in ABN_RE.captures_iter(text) {
        let group = caps.get(1).expect("AU_ABN capture group 1 always present");
        let value = group.as_str();
        let multiplier = check_abn(value).multiplier;
        out.push(Detection {
            start: group.start(),
            end: group.end(),
            entity_type: "business_id".into(),
            score: AU_ABN_BASE_SCORE * multiplier,
            text: value.to_string(),
            source: "regex:AU_ABN".into(),
        });
    }
}

// --- AU_ACN ----------------------------------------------------------------

static ACN_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)(?:(?:ACN|company\s+number|australian\s+company\s*(?:number|no\.?)|ASIC\s*(?:no\.?|number|\#))\s*(?:no\.?|number|\#)?\s*[:.]?\s*)(\d{3}\s?\d{3}\s?\d{3})\b",
    )
    .expect("AU_ACN pattern compiles")
});

fn detect_acn(text: &str, out: &mut Vec<Detection>) {
    for caps in ACN_RE.captures_iter(text) {
        let group = caps.get(1).expect("AU_ACN capture group 1 always present");
        let value = group.as_str();
        let multiplier = check_acn(value).multiplier;
        out.push(Detection {
            start: group.start(),
            end: group.end(),
            entity_type: "business_id".into(),
            score: AU_ACN_BASE_SCORE * multiplier,
            text: value.to_string(),
            source: "regex:AU_ACN".into(),
        });
    }
}

// --- AU_MEDICARE -----------------------------------------------------------

static MEDICARE_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"\b[2-6]\d{3}\s?\d{5}\s?\d{1}\b")
        .expect("AU_MEDICARE pattern compiles")
});

fn detect_medicare(text: &str, out: &mut Vec<Detection>) {
    // Python uses match.span() (no capture group), so we match the whole
    // span. Then run the 10-digit check_medicare which strips spaces.
    for m in MEDICARE_RE.find_iter(text) {
        let value = m.as_str();
        let multiplier = check_medicare(value).multiplier;
        out.push(Detection {
            start: m.start(),
            end: m.end(),
            entity_type: "health_id".into(),
            score: AU_MEDICARE_BASE_SCORE * multiplier,
            text: value.to_string(),
            source: "regex:AU_MEDICARE".into(),
        });
    }
}

// --- AU_DRIVERS_LICENSE ----------------------------------------------------

static DRIVERS_LICENSE_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)(?:(?:driver'?s?\s*licen[sc]e|driving\s*licen[sc]e|DL|RMS|RTA|VicRoads|TMR|DoT|licence\s*(?:no\.?|number|\#))\s*(?:no\.?|number|num|\#|id)?\s*[:.]?\s*)(\d{4}[A-Z]{2}|[A-Z]{1,2}\d{5,8}|\d{6,10})\b",
    )
    .expect("AU_DRIVERS_LICENSE pattern compiles")
});

fn detect_drivers_license(text: &str, out: &mut Vec<Detection>) {
    for caps in DRIVERS_LICENSE_RE.captures_iter(text) {
        let group = caps.get(1).expect("AU_DRIVERS_LICENSE capture group 1 always present");
        let value = group.as_str();
        out.push(Detection {
            start: group.start(),
            end: group.end(),
            entity_type: "identifier".into(),
            score: AU_DRIVERS_LICENSE_SCORE,
            text: value.to_string(),
            source: "regex:AU_DRIVERS_LICENSE".into(),
        });
    }
}

// --- AU_PASSPORT -----------------------------------------------------------

static PASSPORT_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)(?:(?:passport)\s*(?:no\.?|number|\#)?\s*[:.]?\s*)([A-HJ-NPRT-Z][A-HJ-NPRT-Z]?\d{7})\b",
    )
    .expect("AU_PASSPORT pattern compiles")
});

fn detect_passport(text: &str, out: &mut Vec<Detection>) {
    for caps in PASSPORT_RE.captures_iter(text) {
        let group = caps.get(1).expect("AU_PASSPORT capture group 1 always present");
        let value = group.as_str();
        out.push(Detection {
            start: group.start(),
            end: group.end(),
            entity_type: "identifier".into(),
            score: AU_PASSPORT_SCORE,
            text: value.to_string(),
            source: "regex:AU_PASSPORT".into(),
        });
    }
}

// --- AU_PHONE / AU_MOBILE / AU_FREECALL -----------------------------------
//
// Python uses `(?<!\w)` (negative lookbehind for word char). The
// standard `regex` crate does not support lookbehind, so we filter
// matches whose start position is preceded by a word byte
// (ASCII alnum or underscore). For all three patterns the leading
// character class is `+` / `(` / digit (none are word chars), so the
// regex itself is unanchored at the front and the post-filter
// faithfully mirrors `(?<!\w)`.

static PHONE_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:\+61[-.\s]?[2-478]|\(0[2-478]\)|0[-.\s]?[2-478])[-.\s]?\d{4}[-.\s]?\d{4}\b",
    )
    .expect("AU_PHONE pattern compiles")
});

static MOBILE_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?:(?:\+61|0)[-.\s]?4)\d{2}[-.\s]?\d{3}[-.\s]?\d{3}\b")
        .expect("AU_MOBILE pattern compiles")
});

static FREECALL_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:1(?:300|800)[-.\s]?\d{3}[-.\s]?\d{3}|13[-.\s]?\d{2}[-.\s]?\d{2})\b",
    )
    .expect("AU_FREECALL pattern compiles")
});

/// Mirrors Python's `(?<!\w)` constraint at the byte level. Word bytes
/// are ASCII alphanumerics + underscore, the `\w` class in default
/// regex flags. Position 0 is always allowed.
fn is_word_byte_left(text: &str, start: usize) -> bool {
    if start == 0 {
        return false;
    }
    let bytes = text.as_bytes();
    let prev = bytes[start - 1];
    prev.is_ascii_alphanumeric() || prev == b'_'
}

fn detect_phone(text: &str, out: &mut Vec<Detection>) {
    for m in PHONE_RE.find_iter(text) {
        if is_word_byte_left(text, m.start()) {
            continue;
        }
        out.push(Detection {
            start: m.start(),
            end: m.end(),
            entity_type: "phone".into(),
            score: AU_PHONE_SCORE,
            text: m.as_str().to_string(),
            source: "regex:AU_PHONE".into(),
        });
    }
}

fn detect_mobile(text: &str, out: &mut Vec<Detection>) {
    for m in MOBILE_RE.find_iter(text) {
        if is_word_byte_left(text, m.start()) {
            continue;
        }
        out.push(Detection {
            start: m.start(),
            end: m.end(),
            entity_type: "phone".into(),
            score: AU_MOBILE_SCORE,
            text: m.as_str().to_string(),
            source: "regex:AU_MOBILE".into(),
        });
    }
}

fn detect_freecall(text: &str, out: &mut Vec<Detection>) {
    for m in FREECALL_RE.find_iter(text) {
        if is_word_byte_left(text, m.start()) {
            continue;
        }
        out.push(Detection {
            start: m.start(),
            end: m.end(),
            entity_type: "phone".into(),
            score: AU_FREECALL_SCORE,
            text: m.as_str().to_string(),
            source: "regex:AU_FREECALL".into(),
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sources(detections: &[Detection]) -> Vec<&str> {
        detections.iter().map(|d| d.source.as_str()).collect()
    }

    #[test]
    fn empty_text_returns_no_detections() {
        assert!(regex_detections_au("").is_empty());
    }

    #[test]
    fn tfn_with_context_keyword_detected() {
        let detections = regex_detections_au("TFN: 123 456 782");
        assert_eq!(sources(&detections), vec!["regex:AU_TFN"]);
        assert_eq!(detections[0].text, "123 456 782");
        assert_eq!(detections[0].entity_type, "tax_id");
        assert!((detections[0].score - 0.95).abs() < 1e-9);
    }

    #[test]
    fn tfn_without_context_not_matched() {
        // Bare 9-digit run with no keyword → pattern requires context.
        assert!(regex_detections_au("Reference 123456789 in the ledger").is_empty());
    }

    #[test]
    fn drivers_license_three_format_variants() {
        let cases = [
            ("Driver licence 1234AB", "1234AB"),
            ("NSW driver licence 12345678", "12345678"),
            ("Driver's licence AB12345", "AB12345"),
        ];
        for (text, expected) in cases {
            let detections = regex_detections_au(text);
            let dl: Vec<&Detection> = detections
                .iter()
                .filter(|d| d.source == "regex:AU_DRIVERS_LICENSE")
                .collect();
            assert_eq!(dl.len(), 1, "input {text:?} should yield one DL hit");
            assert_eq!(dl[0].text, expected);
        }
    }

    #[test]
    fn passport_excludes_iosq_prefixes() {
        for prefix in ["I", "O", "Q", "S"] {
            let text = format!("Passport: {prefix}1234567");
            let detections = regex_detections_au(&text);
            let pp: Vec<&Detection> = detections
                .iter()
                .filter(|d| d.source == "regex:AU_PASSPORT")
                .collect();
            assert!(pp.is_empty(), "prefix {prefix} must be excluded");
        }
    }

    #[test]
    fn phone_mobile_freecall_classified_correctly() {
        let detections = regex_detections_au("Call 0412 345 678 vs 1300 555 666 vs (02) 9876 5432");
        let mut sources_set: Vec<String> = detections.iter().map(|d| d.source.clone()).collect();
        sources_set.sort();
        assert_eq!(
            sources_set,
            vec!["regex:AU_FREECALL", "regex:AU_MOBILE", "regex:AU_PHONE"]
        );
    }

    #[test]
    fn lookbehind_post_filter_rejects_inline_word_left() {
        // "X0412345678" — `0412345678` follows a letter, so MOBILE
        // must not match here (Python's (?<!\w)). The standard regex
        // engine would return a hit; our post-filter drops it.
        let text = "X0412345678 trailing";
        let detections = regex_detections_au(text);
        assert!(detections
            .iter()
            .all(|d| d.source != "regex:AU_MOBILE"));
    }

    #[test]
    fn invalid_checksum_drops_score_below_presidio_floor() {
        let detections = regex_detections_au("TFN: 999 999 999");
        assert_eq!(detections.len(), 1);
        // 0.95 × 0.37 = 0.3515
        assert!((detections[0].score - 0.3515).abs() < 1e-9);
    }
}
