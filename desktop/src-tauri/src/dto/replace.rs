use serde::{Deserialize, Serialize};

use crate::dto::common::DocumentRef;
use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `ReplacementDto` (sidecar/app/routes/replace.py:23). One
/// entry per detected entity in the session's transformed text.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReplacementDto {
    pub placeholder: String,
    pub entity_type: String,
    pub source: String,
    pub confidence: f64,
}

/// Mirror of `LlmDetectorStatusDto` / `GlinerDetectorStatusDto` —
/// identical shape so we share one type.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DetectorStatusDto {
    pub ran: bool,
    pub reachable: bool,
    pub count: u32,
    #[serde(default)]
    pub error: Option<String>,
}

/// Mirror of `ReplaceResponse` (sidecar/app/routes/replace.py:44).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ReplaceResponse {
    pub document_id: String,
    pub status: String,
    pub replacements: Vec<ReplacementDto>,
    pub transformed_text: String,
    pub source_format: String,
    pub llm_detector: DetectorStatusDto,
    pub gliner_detector: DetectorStatusDto,
}

impl IpcClient {
    /// `POST /api/replace` — run Presidio + GLiNER + L3 replacement on
    /// the extracted session. Idempotent; safe to call repeatedly.
    pub async fn replace(&self, document_id: &str) -> Result<ReplaceResponse, IpcError> {
        let body = DocumentRef::new(document_id);
        self.post_json("/replace", &body).await
    }
}
