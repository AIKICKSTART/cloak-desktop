use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

use crate::dto::ipc::{IpcClient, IpcError, MultipartUpload};

/// Mirror of `PreviewReplacement` (sidecar/app/routes/preview.py:39).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PreviewReplacement {
    pub placeholder: String,
    pub entity_type: String,
    pub source: String,
    pub confidence: f64,
}

/// Mirror of `PreviewResponse` (sidecar/app/routes/preview.py:46).
///
/// "Nothing stored yet" trust moment — the sidecar runs the full
/// redaction pipeline on an ephemeral session and returns a sample.
/// No `documentId` is emitted because nothing was committed to the
/// session store.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PreviewResponse {
    pub filename: String,
    pub level: String,
    pub entity_count: u32,
    pub high_severity_count: u32,
    pub entity_breakdown: BTreeMap<String, u32>,
    pub requires_redaction: bool,
    pub transformed_sample: String,
    pub replacements: Vec<PreviewReplacement>,
    pub sample_truncated: bool,
    pub source_format: String,
}

fn mime_for_filename(filename: &str) -> &'static str {
    let lower = filename.to_lowercase();
    if lower.ends_with(".pdf") {
        "application/pdf"
    } else if lower.ends_with(".docx") {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    } else if lower.ends_with(".xlsx") {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    } else {
        "application/octet-stream"
    }
}

impl IpcClient {
    /// `POST /api/preview` (multipart) — run the full redaction pipeline
    /// on the file WITHOUT persisting a session. Returns a sample for
    /// the "drop file → confirm classification" trust moment.
    pub async fn preview_file(
        &self,
        bytes: Vec<u8>,
        filename: &str,
    ) -> Result<PreviewResponse, IpcError> {
        let upload = MultipartUpload {
            file_field: "file".into(),
            bytes,
            filename: filename.into(),
            mime: mime_for_filename(filename).into(),
            form_fields: Vec::new(),
            extra_headers: Vec::new(),
        };
        self.post_multipart("/preview", upload).await
    }
}
