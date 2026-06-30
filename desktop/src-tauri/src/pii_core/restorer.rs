//! Streaming restorer — bit-exact port of
//! `sidecar/app/services/restorer.py`.
//!
//! Swaps synthetic values + `{{TYPE_N}}` placeholders back to
//! originals in an LLM token stream, holding back enough tail to span
//! chunk boundaries.
//!
//! The Python source relies on Python's char-indexed string slicing,
//! so we maintain the buffer as `Vec<char>` to mirror that. Byte-
//! based math would diverge on Unicode (e.g. non-ASCII synthetic
//! values like `Søren Müller`).
//!
//! Unicode dash folding mirrors `_DASH_FOLD` in the Python source —
//! seven dash codepoints collapse to ASCII `-` so MiniMax-style
//! `U+2011` non-breaking hyphens still hit ASCII-keyed synthetic
//! maps.
//!
//! AC-9 / AC-10 from the PRD.

use std::collections::BTreeMap;

use once_cell::sync::Lazy;
use regex::Regex;

/// Mirrors `_PLACEHOLDER_PATTERN` (restorer.py:34).
static PLACEHOLDER_PATTERN: Lazy<Regex> =
    Lazy::new(|| Regex::new(r"\{\{[A-Z_]+_\d+\}\}").expect("placeholder pattern compiles"));

/// Collapse every Unicode dash variant to ASCII `-`. Mirrors `_DASH_FOLD`
/// + `_fold_dashes` in restorer.py.
pub fn fold_dashes(input: &str) -> String {
    input
        .chars()
        .map(|character| match character {
            '\u{2010}'  // hyphen
            | '\u{2011}'  // non-breaking hyphen — MiniMax's default in IDs
            | '\u{2012}'  // figure dash
            | '\u{2013}'  // en-dash
            | '\u{2014}'  // em-dash
            | '\u{2015}'  // horizontal bar
            | '\u{2212}'  // minus sign
            => '-',
            other => other,
        })
        .collect()
}

/// Stateful streaming restorer. Construct with placeholder + synthetic
/// maps; call `feed(chunk)` repeatedly, then `flush()` once.
pub struct Restorer {
    placeholder_map: BTreeMap<String, String>,
    /// Synthetic substitutions sorted longest-key-first so a synthetic
    /// full name beats its first-name substring. Empty / equal entries
    /// are dropped at construction.
    synth_items: Vec<(String, String)>,
    /// Longest synthetic key length, in CHARS — matches Python's `len()`
    /// semantics on `str`.
    max_synth_len: usize,
    buffer: Vec<char>,
}

impl Restorer {
    pub fn new(
        placeholder_to_value: BTreeMap<String, String>,
        synthetic_to_value: BTreeMap<String, String>,
    ) -> Self {
        let mut items: Vec<(String, String)> = synthetic_to_value
            .into_iter()
            .filter(|(key, value)| !key.is_empty() && !value.is_empty() && key != value)
            .map(|(key, value)| (fold_dashes(&key), value))
            .collect();
        // Longest-first by char count (Python uses `len()` on str).
        items.sort_by_key(|item| std::cmp::Reverse(item.0.chars().count()));
        let max_synth_len = items
            .iter()
            .map(|(key, _)| key.chars().count())
            .max()
            .unwrap_or(0);
        Self {
            placeholder_map: placeholder_to_value,
            synth_items: items,
            max_synth_len,
            buffer: Vec::new(),
        }
    }

    /// Append a chunk and emit any safely-restored prefix.
    pub fn feed(&mut self, chunk: &str) -> String {
        let folded = fold_dashes(chunk);
        self.buffer.extend(folded.chars());
        self.drain(false)
    }

    /// Emit the remaining buffer at end-of-stream.
    pub fn flush(&mut self) -> String {
        self.drain(true)
    }

    fn drain(&mut self, final_flush: bool) -> String {
        let mut text: String = self.buffer.iter().collect();

        if !self.placeholder_map.is_empty() {
            text = self
                .substitute_placeholders(&text)
                .into_owned();
        }

        for (synth, original) in &self.synth_items {
            if text.contains(synth.as_str()) {
                text = text.replace(synth.as_str(), original);
            }
        }

        self.buffer = text.chars().collect();

        if final_flush {
            return self.buffer.drain(..).collect();
        }

        let safe = self.safe_emit_index();
        let out: String = self.buffer[..safe].iter().collect();
        self.buffer.drain(..safe);
        out
    }

    fn substitute_placeholders<'a>(&'a self, text: &'a str) -> std::borrow::Cow<'a, str> {
        PLACEHOLDER_PATTERN.replace_all(text, |caps: &regex::Captures<'_>| {
            let key = caps.get(0).expect("group 0 always present").as_str();
            self.placeholder_map
                .get(key)
                .cloned()
                .unwrap_or_else(|| key.to_string())
        })
    }

    /// Hold back the tail whenever it could still be the start of a
    /// substitutable match — a placeholder or any synthetic value.
    /// Mirrors `_safe_emit_index` (restorer.py:142).
    fn safe_emit_index(&self) -> usize {
        let length_chars = self.buffer.len();
        let mut hold = 0usize;

        // Placeholder lookbehind. `{{` and `}}` are ASCII so byte index
        // from `rfind` aligns with chars-before via a chars().count().
        let text: String = self.buffer.iter().collect();
        if let Some(last_open_byte) = text.rfind("{{") {
            let after_byte = last_open_byte + 2;
            if !text[after_byte..].contains("}}") {
                let last_open_chars = text[..last_open_byte].chars().count();
                hold = hold.max(length_chars - last_open_chars);
            }
        } else if text.ends_with('{') {
            hold = hold.max(1);
        }

        // Synthetic-value lookbehind — hold last (max_synth_len - 1) chars
        // so the next chunk can complete any in-flight match.
        if self.max_synth_len > 1 {
            hold = hold.max(self.max_synth_len - 1);
        }

        length_chars.saturating_sub(hold)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map_of(pairs: &[(&str, &str)]) -> BTreeMap<String, String> {
        pairs
            .iter()
            .map(|(key, value)| ((*key).to_string(), (*value).to_string()))
            .collect()
    }

    #[test]
    fn fold_dashes_collapses_seven_unicode_variants() {
        for ch in ['\u{2010}', '\u{2011}', '\u{2012}', '\u{2013}', '\u{2014}', '\u{2015}', '\u{2212}'] {
            let mut s = String::new();
            s.push(ch);
            assert_eq!(fold_dashes(&s), "-", "codepoint U+{:04X} should fold", ch as u32);
        }
    }

    #[test]
    fn fold_dashes_passes_through_ascii() {
        assert_eq!(fold_dashes("UPI-TYR-59105"), "UPI-TYR-59105");
    }

    #[test]
    fn synthetic_replacement_in_single_chunk() {
        let mut restorer = Restorer::new(
            BTreeMap::new(),
            map_of(&[("James Nguyen", "John Smith")]),
        );
        let mut out = restorer.feed("Hello James Nguyen!");
        out.push_str(&restorer.flush());
        assert_eq!(out, "Hello John Smith!");
    }

    #[test]
    fn placeholder_replacement_in_single_chunk() {
        let mut restorer = Restorer::new(
            map_of(&[("{{PERSON_1}}", "John Smith")]),
            BTreeMap::new(),
        );
        let mut out = restorer.feed("Hi {{PERSON_1}}, your file...");
        out.push_str(&restorer.flush());
        assert_eq!(out, "Hi John Smith, your file...");
    }

    #[test]
    fn longest_first_beats_substring() {
        let mut restorer = Restorer::new(
            BTreeMap::new(),
            map_of(&[("James", "JFAKE"), ("James Nguyen", "John Smith")]),
        );
        let mut out = restorer.feed("Hello James Nguyen!");
        out.push_str(&restorer.flush());
        assert_eq!(out, "Hello John Smith!");
    }

    #[test]
    fn unicode_dash_in_chunk_folds_before_match() {
        let mut restorer = Restorer::new(
            BTreeMap::new(),
            map_of(&[("UPI-TYR-59105", "XYZ-001-12345")]),
        );
        let mut out = restorer.feed("Code: UPI\u{2011}TYR\u{2011}59105 done.");
        out.push_str(&restorer.flush());
        assert_eq!(out, "Code: XYZ-001-12345 done.");
    }

    #[test]
    fn empty_keys_filtered_at_construction() {
        let mut restorer = Restorer::new(
            BTreeMap::new(),
            map_of(&[("", "no-replace"), ("real", "swapped")]),
        );
        let mut out = restorer.feed("real");
        out.push_str(&restorer.flush());
        assert_eq!(out, "swapped");
    }

    #[test]
    fn key_equal_to_value_filtered() {
        // If synth == original, replacing is a no-op — and worse, it can
        // mask future updates. Filter at construction.
        let mut restorer = Restorer::new(
            BTreeMap::new(),
            map_of(&[("same", "same"), ("real", "swapped")]),
        );
        let mut out = restorer.feed("same real");
        out.push_str(&restorer.flush());
        assert_eq!(out, "same swapped");
    }

    #[test]
    fn safe_emit_holds_partial_brace_pair() {
        let mut restorer = Restorer::new(
            map_of(&[("{{PERSON_1}}", "John Smith")]),
            BTreeMap::new(),
        );
        // Partial `{{PER` should be held until the `}}` closer arrives.
        let part1 = restorer.feed("Hi {{PER");
        assert!(!part1.contains("{{PER"));
        let part2 = restorer.feed("SON_1}} done");
        let tail = restorer.flush();
        let combined = format!("{part1}{part2}{tail}");
        assert_eq!(combined, "Hi John Smith done");
    }

    #[test]
    fn empty_input_emits_nothing() {
        let mut restorer = Restorer::new(BTreeMap::new(), BTreeMap::new());
        assert_eq!(restorer.feed(""), "");
        assert_eq!(restorer.flush(), "");
    }
}
