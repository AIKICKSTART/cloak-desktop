// Rust port of the Python L1 detector + checksum + replacer + Restorer
// stack. Per ADR-0004 this lands incrementally: R2a (this PR) ports the
// AU regex hot path; R2b adds phi_map + vault; R2c adds replacer +
// Restorer + audit chain; R2d wires the runtime feature flag
// (CLOAK_CORE = python | rust | dual).
//
// god-node coverage floor (Phase J gate): every parity-critical entry
// point in this tree carries ≥80% line coverage. The parity tests in
// `tests/parity_*.rs` are the primary gate; unit tests guard the
// individual building blocks (checksum algorithms, regex compilation).

pub mod audit_chain;
pub mod checksum;
pub mod core_mode;
pub mod dual_run;
pub mod regex_au;
pub mod restorer;
pub mod substitute;
pub mod vault;
