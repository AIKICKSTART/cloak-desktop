use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `RevealItem` (sidecar/app/routes/reveal.py:24). Synthetic →
/// original mapping for the chat panel's "Reveal originals" toggle.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct RevealItem {
    pub synthetic: String,
    pub original: String,
}

/// Mirror of `RevealResponse` (sidecar/app/routes/reveal.py:29).
///
/// The originals returned here cross from sidecar → desktop shell, both
/// of which are inside the trust boundary (ADR-0001). The desktop shell
/// MUST NOT forward this response to remote inference, telemetry, or
/// crash reports — Sentry sanitiser (ADR-0008) is the backstop.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RevealResponse {
    pub document_id: String,
    pub items: Vec<RevealItem>,
}

impl IpcClient {
    /// `GET /api/reveal/{documentId}` → synthetic→original map.
    pub async fn get_reveal(&self, document_id: &str) -> Result<RevealResponse, IpcError> {
        let path = format!("/reveal/{document_id}");
        self.get_json(&path).await
    }
}
