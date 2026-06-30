use serde::{Deserialize, Serialize};

use crate::dto::common::DocumentRef;
use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `SegmentDto` (sidecar/app/routes/extract.py:23).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SegmentDto {
    pub segment_id: String,
    #[serde(rename = "type")]
    pub segment_type: String,
    pub text: String,
}

/// Mirror of `FormFieldDto` (sidecar/app/routes/extract.py:29). Only
/// populated for PDF sessions with AcroForms.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FormFieldDto {
    pub name: String,
    pub value: String,
    pub entity_type: String,
    pub source: String,
}

/// Mirror of `ExtractResponse` (sidecar/app/routes/extract.py:36).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ExtractResponse {
    pub document_id: String,
    pub status: String,
    pub segments: Vec<SegmentDto>,
    pub form_fields: Vec<FormFieldDto>,
    pub source_format: String,
    #[serde(default)]
    pub demo_slug: Option<String>,
}

impl IpcClient {
    /// `POST /api/extract` — run format-aware extraction on a session.
    /// Returns segments + form fields. Required before `/api/replace`.
    pub async fn extract(&self, document_id: &str) -> Result<ExtractResponse, IpcError> {
        let body = DocumentRef::new(document_id);
        self.post_json("/extract", &body).await
    }
}
