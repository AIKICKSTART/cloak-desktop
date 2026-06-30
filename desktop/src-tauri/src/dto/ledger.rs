use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `LedgerItemDto` (sidecar/app/routes/ledger.py:12).
///
/// `synthetic` is `None` when `policy == "retain"` (entity intentionally
/// kept original — e.g. policy whitelist). `policy` defaults to `"swap"`.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LedgerItem {
    pub placeholder: String,
    pub entity_type: String,
    pub confidence: f64,
    pub source: String,
    pub original: String,
    #[serde(default)]
    pub synthetic: Option<String>,
    #[serde(default = "default_policy")]
    pub policy: String,
}

fn default_policy() -> String {
    "swap".to_string()
}

/// Mirror of `LedgerResponse` (sidecar/app/routes/ledger.py:22).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LedgerResponse {
    pub document_id: String,
    pub items: Vec<LedgerItem>,
}

impl IpcClient {
    /// `GET /api/ledger/{documentId}` → the placeholder-to-synthetic ledger
    /// for a session. The originals never leave the sidecar; this endpoint
    /// returns them only because the caller is the desktop shell, which is
    /// inside the trust boundary (ADR-0001).
    pub async fn get_ledger(&self, document_id: &str) -> Result<LedgerResponse, IpcError> {
        let path = format!("/ledger/{document_id}");
        self.get_json(&path).await
    }
}
