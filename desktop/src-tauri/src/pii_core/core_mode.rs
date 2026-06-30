//! Runtime feature-flag selector for the Rust core port. Implements
//! the runtime side of UltraPlan v0.2.0 R2d (ADR-0004).
//!
//! ## Modes
//!
//! `CLOAK_CORE` selects between three runtime behaviours:
//!
//! - `python` (default): Tauri shell talks to the Python sidecar for
//!   every step (detection, phi_map, replacer, Restorer, audit chain).
//!   The Rust `pii_core` modules compile but are unused at runtime.
//!
//! - `rust`: reserved for a future release once a Rust-side request
//!   handler exists. For v0.2.0, parsing this mode succeeds but the
//!   Tauri shell rejects it at startup with a clear message — there is
//!   no Rust runtime to dispatch to yet. Provided here so the env
//!   knob's surface is complete and tested.
//!
//! - `dual`: same as `python` for the user-visible path, plus runs the
//!   Rust port in parallel as a CI / observability oracle and emits
//!   diff events to Sentry (ADR-0008 sanitiser-clean) on divergence.
//!   v0.2.0 wires the harness for `regex_au` only — the rest of the
//!   pipeline lights up as later substories land Rust runtime
//!   coverage.
//!
//! ## CI gate
//!
//! The parity test suite in `tests/parity_*` already exercises the
//! Rust port against Python golden fixtures on every PR. The runtime
//! `dual` mode is the production-side observability layer that
//! catches regressions where input distribution differs from the
//! fixture set.

use std::env;

/// Which core handles a session.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CloakCore {
    Python,
    Rust,
    Dual,
}

impl CloakCore {
    /// Resolve from the `CLOAK_CORE` env var. Unset / empty / unknown
    /// values fall back to `Python` (the safe default — no behaviour
    /// change for users who do not opt in).
    pub fn from_env() -> Self {
        match env::var("CLOAK_CORE") {
            Ok(value) => Self::parse(&value).unwrap_or(Self::Python),
            Err(_) => Self::Python,
        }
    }

    /// Parse a single value. Returns `None` for unrecognised input so
    /// callers can decide whether to warn or silently fall back.
    pub fn parse(value: &str) -> Option<Self> {
        match value.trim().to_ascii_lowercase().as_str() {
            "python" | "py" | "" => Some(Self::Python),
            "rust" | "rs" => Some(Self::Rust),
            "dual" | "both" => Some(Self::Dual),
            _ => None,
        }
    }

    /// Stable string the frontend / logs can display. Mirrors the
    /// canonical env-var spelling.
    pub const fn label(self) -> &'static str {
        match self {
            Self::Python => "python",
            Self::Rust => "rust",
            Self::Dual => "dual",
        }
    }

    /// Whether the Rust pii_core path participates at runtime. `Dual`
    /// runs Rust as a comparator; `Rust` runs Rust as the primary
    /// (not yet wired in v0.2.0). `Python` does not invoke Rust at
    /// runtime.
    pub const fn runs_rust(self) -> bool {
        matches!(self, Self::Rust | Self::Dual)
    }

    /// Whether divergence between runtimes should be surfaced as
    /// telemetry. Only `Dual` emits comparison diffs.
    pub const fn emits_diff(self) -> bool {
        matches!(self, Self::Dual)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_known_aliases() {
        assert_eq!(CloakCore::parse("python"), Some(CloakCore::Python));
        assert_eq!(CloakCore::parse("py"), Some(CloakCore::Python));
        assert_eq!(CloakCore::parse(""), Some(CloakCore::Python));
        assert_eq!(CloakCore::parse("rust"), Some(CloakCore::Rust));
        assert_eq!(CloakCore::parse("rs"), Some(CloakCore::Rust));
        assert_eq!(CloakCore::parse("dual"), Some(CloakCore::Dual));
        assert_eq!(CloakCore::parse("both"), Some(CloakCore::Dual));
    }

    #[test]
    fn parse_is_case_insensitive_and_trims() {
        assert_eq!(CloakCore::parse("  RUST "), Some(CloakCore::Rust));
        assert_eq!(CloakCore::parse("Dual"), Some(CloakCore::Dual));
    }

    #[test]
    fn parse_unknown_returns_none() {
        assert_eq!(CloakCore::parse("unknown"), None);
        assert_eq!(CloakCore::parse("javascript"), None);
    }

    #[test]
    fn label_round_trips_through_parse() {
        for mode in [CloakCore::Python, CloakCore::Rust, CloakCore::Dual] {
            let label = mode.label();
            assert_eq!(CloakCore::parse(label), Some(mode));
        }
    }

    #[test]
    fn runs_rust_and_emits_diff_align_with_mode() {
        assert!(!CloakCore::Python.runs_rust());
        assert!(!CloakCore::Python.emits_diff());

        assert!(CloakCore::Rust.runs_rust());
        assert!(!CloakCore::Rust.emits_diff());

        assert!(CloakCore::Dual.runs_rust());
        assert!(CloakCore::Dual.emits_diff());
    }
}
