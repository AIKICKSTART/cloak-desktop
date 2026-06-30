//! Telemetry trust-boundary. Implements ADR-0008.
//!
//! The Sentry SDK fires `before_send` on every captured event. We
//! route the event through `sanitise::sanitise_event_value`, which
//! strips:
//!
//! - stack-frame locals (`vars`) — can carry raw PII held mid-redact.
//! - file paths beyond the first `/src/` segment — leaks usernames.
//! - request bodies + cookies + arbitrary headers.
//! - breadcrumb `data` payloads + free-form `message` strings.
//! - any `extra` / context entries whose key matches a secret regex
//!   (`token`, `secret`, `key`, `password`, `credential`, `bearer`,
//!   `api[-_ ]?key`).
//! - the entire `user` block (Cloak never sets it; if anything ever
//!   does, it gets stripped).
//!
//! Allow-listed pass-throughs:
//!
//! - `event_id`, `timestamp`, `level`, `logger`, `platform`,
//!   `release`, `environment`, `os`, `runtime`, `app version`, `tags`
//!   (whitelisted at construction time).
//! - `breadcrumbs[].category` + `breadcrumbs[].level` + `breadcrumbs[].timestamp`.
//! - `exception[].type` + `exception[].value` (panic message; never
//!   panic with raw PII — see ADR-0009).
//!
//! v0.2.0 ships the sanitiser. The actual Sentry SDK init (DSN env,
//! ClientOptions wiring, panic hook) is a follow-up substory once
//! the DSN is provisioned. The sanitiser is the load-bearing piece —
//! it is the trust-boundary gate, the SDK is plumbing.

pub mod sanitise;
