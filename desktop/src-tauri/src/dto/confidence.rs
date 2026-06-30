use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `ConfidenceResponse` (sidecar/app/routes/confidence.py:13).
///
/// Substitution Confidence Score (SCS) breakdown — `score` is the
/// composite. The four sub-scores in `[0.0, 1.0]` feed it. Counters
/// (`entities_total` etc.) are diagnostics surfaced to the UI panel.
///
/// `airlockPass` is the trust-boundary check — must be 1.0 for a clean
/// session. Anything below requires review before the user proceeds.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ConfidenceResponse {
    pub document_id: String,
    pub score: f64,
    pub entity_coverage: f64,
    pub type_preservation: f64,
    pub structural_integrity: f64,
    pub airlock_pass: f64,
    pub entities_total: u32,
    pub entities_missing_synthetic: u32,
    pub placeholders_remaining: u32,
    pub originals_leaked: u32,
}

impl IpcClient {
    /// `GET /api/confidence/{documentId}` → SCS breakdown for the session.
    pub async fn get_confidence(
        &self,
        document_id: &str,
    ) -> Result<ConfidenceResponse, IpcError> {
        let path = format!("/confidence/{document_id}");
        self.get_json(&path).await
    }
}
