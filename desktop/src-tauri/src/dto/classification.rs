use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `ClassificationResponse` (sidecar/app/routes/classification.py:15).
/// `level` is one of: `PUBLIC | INTERNAL | CONFIDENTIAL | RESTRICTED` — kept
/// as `String` here rather than an enum to avoid a breaking change if the
/// sidecar adds a new band.
///
/// `entity_breakdown` is BTreeMap so iteration order is stable (helps tests).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ClassificationResponse {
    pub document_id: String,
    pub level: String,
    pub entity_count: u32,
    pub high_severity_count: u32,
    pub entity_breakdown: BTreeMap<String, u32>,
    pub requires_redaction: bool,
}

impl IpcClient {
    /// `GET /api/classification/{documentId}` → sensitivity classification.
    pub async fn get_classification(
        &self,
        document_id: &str,
    ) -> Result<ClassificationResponse, IpcError> {
        let path = format!("/classification/{document_id}");
        self.get_json(&path).await
    }
}
