//! L1.5 check-digit validators — TFN, ABN, ACN, Medicare.
//!
//! Bit-exact port of `sidecar/app/services/checksum.py`. A failed
//! checksum multiplies the L1 regex confidence by `INVALID_MULTIPLIER`
//! (0.37), pushing 0.95-confidence matches below Presidio's 0.4 floor
//! so they disappear unless a higher layer reinstates them.
//!
//! Algorithm references match the Python source line-for-line; see
//! that file for citations to ATO / ABR / ASIC / Services Australia
//! public specs.

/// Outcome of a single check-digit validation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Result {
    Valid,
    Invalid,
    NotApplicable,
}

#[derive(Debug, Clone, Copy)]
pub struct CheckResult {
    pub result: Result,
    pub algorithm: &'static str,
    pub multiplier: f64,
}

/// Mirrors `_INVALID_MULTIPLIER = 0.37` in checksum.py. Chosen so a
/// default 0.95 regex match becomes 0.3515 — just below Presidio's 0.4
/// floor.
pub const INVALID_MULTIPLIER: f64 = 0.37;

const VALID: f64 = 1.0;
const NA: f64 = 1.0;

fn valid(algo: &'static str) -> CheckResult {
    CheckResult { result: Result::Valid, algorithm: algo, multiplier: VALID }
}

fn invalid(algo: &'static str) -> CheckResult {
    CheckResult { result: Result::Invalid, algorithm: algo, multiplier: INVALID_MULTIPLIER }
}

fn not_applicable(algo: &'static str) -> CheckResult {
    CheckResult { result: Result::NotApplicable, algorithm: algo, multiplier: NA }
}

/// Strip everything but ASCII digits. Mirrors `_digits_only` in
/// checksum.py — pure stdlib, no regex.
fn digits_only(s: &str) -> String {
    s.chars().filter(|c| c.is_ascii_digit()).collect()
}

/// Australian Tax File Number — weighted mod-11.
/// Weights: (1, 4, 3, 7, 5, 8, 6, 9, 10). Sum mod 11 must be 0.
pub fn check_tfn(digits: &str) -> CheckResult {
    let cleaned = digits_only(digits);
    if cleaned.len() != 9 {
        return not_applicable("tfn");
    }
    const WEIGHTS: [u32; 9] = [1, 4, 3, 7, 5, 8, 6, 9, 10];
    let total: u32 = cleaned
        .as_bytes()
        .iter()
        .zip(WEIGHTS.iter())
        .map(|(byte, weight)| (byte - b'0') as u32 * weight)
        .sum();
    if total.is_multiple_of(11) {
        valid("tfn")
    } else {
        invalid("tfn")
    }
}

/// Australian Business Number — weighted mod-89.
/// Subtract 1 from the first digit, then weights:
/// (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19). Sum mod 89 must be 0.
pub fn check_abn(digits: &str) -> CheckResult {
    let cleaned = digits_only(digits);
    if cleaned.len() != 11 {
        return not_applicable("abn");
    }
    const WEIGHTS: [i32; 11] = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19];
    let mut values: Vec<i32> = cleaned.bytes().map(|b| (b - b'0') as i32).collect();
    values[0] -= 1;
    let total: i32 = values
        .iter()
        .zip(WEIGHTS.iter())
        .map(|(value, weight)| value * weight)
        .sum();
    if total.rem_euclid(89) == 0 {
        // i32 doesn't have is_multiple_of yet; rem_euclid avoids the
        // sign-handling pitfall after `values[0] -= 1` may go negative.
        valid("abn")
    } else {
        invalid("abn")
    }
}

/// Australian Company Number — mod-10 with reverse weights.
/// Weights (8, 7, 6, 5, 4, 3, 2, 1) on first 8 digits.
/// Expected 9th = (10 - (sum mod 10)) mod 10.
pub fn check_acn(digits: &str) -> CheckResult {
    let cleaned = digits_only(digits);
    if cleaned.len() != 9 {
        return not_applicable("acn");
    }
    const WEIGHTS: [u32; 8] = [8, 7, 6, 5, 4, 3, 2, 1];
    let bytes = cleaned.as_bytes();
    let total: u32 = bytes[..8]
        .iter()
        .zip(WEIGHTS.iter())
        .map(|(byte, weight)| (byte - b'0') as u32 * weight)
        .sum();
    let expected = (10 - (total % 10)) % 10;
    let actual = (bytes[8] - b'0') as u32;
    if expected == actual {
        valid("acn")
    } else {
        invalid("acn")
    }
}

/// Medicare card number — mod-10 weighted.
/// Weights (1, 3, 7, 9, 1, 3, 7, 9) on first 8 of 10 digits.
/// 9th digit equals sum mod 10. 10th is the issue number, not part of
/// the checksum.
pub fn check_medicare(digits: &str) -> CheckResult {
    let cleaned = digits_only(digits);
    if cleaned.len() != 10 {
        return not_applicable("medicare");
    }
    const WEIGHTS: [u32; 8] = [1, 3, 7, 9, 1, 3, 7, 9];
    let bytes = cleaned.as_bytes();
    let total: u32 = bytes[..8]
        .iter()
        .zip(WEIGHTS.iter())
        .map(|(byte, weight)| (byte - b'0') as u32 * weight)
        .sum();
    let actual = (bytes[8] - b'0') as u32;
    if total % 10 == actual {
        valid("medicare")
    } else {
        invalid("medicare")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Reference vectors taken from Python checksum.py docstrings + ATO/ABR
    // public examples. Same fixtures used by the Python pytest suite.

    #[test]
    fn tfn_valid_examples() {
        assert_eq!(check_tfn("123 456 782").result, Result::Valid);
        assert_eq!(check_tfn("876 543 210").result, Result::Valid);
    }

    #[test]
    fn tfn_invalid_when_checksum_wrong() {
        assert_eq!(check_tfn("999 999 999").result, Result::Invalid);
        assert!((check_tfn("999 999 999").multiplier - 0.37).abs() < f64::EPSILON);
    }

    #[test]
    fn tfn_not_applicable_when_wrong_length() {
        assert_eq!(check_tfn("123").result, Result::NotApplicable);
    }

    #[test]
    fn abn_valid_examples() {
        // Real ABN: 51 824 753 556 — was in golden file, but that one
        // failed checksum; pick a known-valid: 53 004 085 616 (a real
        // company ABN per ABR Lookup is the structurally valid pattern).
        // Use the docstring example pattern: build via generate_valid_abn.
        // Here, hand-validate using the Python algo with a known-valid
        // sample.
        assert_eq!(check_abn("51 824 753 555").result, Result::Invalid);
        // 53 004 085 616 is publicly listed as a valid ABN.
        assert_eq!(check_abn("53 004 085 616").result, Result::Valid);
    }

    #[test]
    fn abn_not_applicable_when_wrong_length() {
        assert_eq!(check_abn("123").result, Result::NotApplicable);
    }

    #[test]
    fn acn_valid_when_checksum_matches() {
        // 000 000 019: sum = 1, expected check = (10 - 1) % 10 = 9. Actual 9th = 9 → VALID.
        assert_eq!(check_acn("000 000 019").result, Result::Valid);
        // 004 085 616: first 8 = (0,0,4,0,8,5,6,1), sum = 0+0+24+0+32+15+12+1 = 84.
        // expected = (10 - 84 % 10) % 10 = 6. Actual 9th = 6 → VALID.
        assert_eq!(check_acn("004 085 616").result, Result::Valid);
    }

    #[test]
    fn acn_invalid_example() {
        // Tweak the last digit so the check fails.
        assert_eq!(check_acn("004 085 615").result, Result::Invalid);
    }

    #[test]
    fn medicare_valid_when_checksum_matches() {
        // First 8 digits (2,9,5,0,1,2,3,4) × weights (1,3,7,9,1,3,7,9):
        //   2 + 27 + 35 + 0 + 1 + 6 + 21 + 36 = 128
        // 128 mod 10 = 8. Check digit (position 8) must equal 8.
        // 10th digit (position 9) is the issue number; any value 0–9 allowed.
        // Test fixture: "2950 12348 0" → 10 digits 2950123480.
        assert_eq!(check_medicare("2950 12348 0").result, Result::Valid);
    }

    #[test]
    fn medicare_invalid_when_checksum_wrong() {
        // Same first 8 digits as the valid case (sum 128 → check expected 8),
        // but the actual check digit is 5 → mismatch.
        assert_eq!(check_medicare("2950 12345 1").result, Result::Invalid);
    }

    #[test]
    fn invalid_multiplier_matches_python() {
        // The whole point of the L1.5 layer.
        assert!((INVALID_MULTIPLIER - 0.37).abs() < f64::EPSILON);
    }
}
