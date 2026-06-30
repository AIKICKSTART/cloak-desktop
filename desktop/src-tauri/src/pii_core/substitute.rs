//! Placeholder substitution — bit-exact port of `_substitute` and
//! `_PLACEHOLDER_PATTERN` from `sidecar/app/services/phi_mapper.py`.
//!
//! The placeholder syntax is `{{TYPE_N}}` where `TYPE` is uppercase
//! letters/underscores and `N` is one or more digits. Every match is
//! looked up in the supplied mapping; misses are passed through
//! unchanged so the UI can render `{{TYPE_N}}` for any synthesis-skip.

use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::BTreeMap;

/// Mirrors `_PLACEHOLDER_PATTERN` (phi_mapper.py:149).
static PLACEHOLDER_PATTERN: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"\{\{[A-Z_]+_\d+\}\}").expect("placeholder pattern compiles"));

/// Substitute `{{TYPE_N}}` placeholders in `text` using `mapping`.
/// Misses pass through unchanged.
pub fn substitute(text: &str, mapping: &BTreeMap<String, String>) -> String {
    PLACEHOLDER_PATTERN
        .replace_all(text, |caps: &regex::Captures<'_>| {
            let key = caps.get(0).expect("group 0 always present").as_str();
            mapping
                .get(key)
                .cloned()
                .unwrap_or_else(|| key.to_string())
        })
        .into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map_of(pairs: &[(&str, &str)]) -> BTreeMap<String, String> {
        pairs
            .iter()
            .map(|(k, v)| ((*k).to_string(), (*v).to_string()))
            .collect()
    }

    #[test]
    fn replaces_known_placeholder() {
        let map = map_of(&[("{{PERSON_1}}", "Sam Reed")]);
        let out = substitute("Hello {{PERSON_1}}.", &map);
        assert_eq!(out, "Hello Sam Reed.");
    }

    #[test]
    fn passes_through_unknown_placeholder() {
        let map = map_of(&[]);
        let out = substitute("Hello {{PERSON_1}}.", &map);
        assert_eq!(out, "Hello {{PERSON_1}}.");
    }

    #[test]
    fn replaces_multiple_distinct_placeholders() {
        let map = map_of(&[
            ("{{PERSON_1}}", "Sam Reed"),
            ("{{ORG_1}}", "Atlas Co"),
        ]);
        let out = substitute("{{PERSON_1}} works at {{ORG_1}}.", &map);
        assert_eq!(out, "Sam Reed works at Atlas Co.");
    }

    #[test]
    fn replaces_repeated_placeholder_each_time() {
        let map = map_of(&[("{{PERSON_1}}", "Sam Reed")]);
        let out = substitute("{{PERSON_1}} == {{PERSON_1}}", &map);
        assert_eq!(out, "Sam Reed == Sam Reed");
    }

    #[test]
    fn ignores_lowercase_or_malformed_placeholders() {
        // Pattern requires uppercase TYPE and trailing _N digits.
        let map = map_of(&[("{{person_1}}", "should-not-match")]);
        let out = substitute("Hello {{person_1}} and {{TYPE}} and {{}}", &map);
        assert_eq!(out, "Hello {{person_1}} and {{TYPE}} and {{}}");
    }

    #[test]
    fn empty_text_returns_empty() {
        let map = map_of(&[]);
        assert_eq!(substitute("", &map), "");
    }
}
