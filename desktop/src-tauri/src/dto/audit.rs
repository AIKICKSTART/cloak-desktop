use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `AuditEvent` (sidecar/app/routes/audit.py:14). Wire field names
/// are snake_case here — Rust default matches.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AuditEvent {
    pub event_id: String,
    pub created_at: String,
    pub entity_type: String,
    pub entity_hash: String,
    pub match_context: String,
    pub severity: String,
    pub chain_hash: String,
}

/// Mirror of `AuditResponse` (sidecar/app/routes/audit.py:24).
///
/// `chainValid` reflects `BurnProtocolLog.verify_chain()` — a sealed C9
/// invariant. Any false from the sidecar must be surfaced to the user
/// loudly: integrity of the audit log has failed.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AuditResponse {
    pub document_id: String,
    pub chain_valid: bool,
    pub events: Vec<AuditEvent>,
}

impl IpcClient {
    /// `GET /api/audit/{documentId}` → audit chain + events for a session.
    pub async fn get_audit(&self, document_id: &str) -> Result<AuditResponse, IpcError> {
        let path = format!("/audit/{document_id}");
        self.get_json(&path).await
    }
}
