// Typed IPC layer between the Tauri shell and the local sidecar (Python today,
// Rust core post R2). Every command serialises a typed DTO, signs the request
// with the local bearer token, and deserialises a typed response.
//
// Boundary rule (ADR-0001): the IPC layer ONLY speaks to http://127.0.0.1:{port}.
// Network egress to anything else is a trust-boundary violation.
//
// Test pattern: every IpcClient method has an integration test in tests/
// using httpmock. Tauri commands are thin wrappers that build the client
// from State<ManagedSidecar> + State<SidecarPort>.

pub mod ask;
pub mod audit;
pub mod binary;
pub mod canvas;
pub mod classification;
pub mod common;
pub mod confidence;
pub mod extract;
pub mod generate;
pub mod ipc;
pub mod ledger;
pub mod models;
pub mod pii_chips;
pub mod pii_mark;
pub mod preview;
pub mod preview_edit;
pub mod replace;
pub mod reveal;
pub mod studio;
pub mod synthesize;
pub mod upload;
