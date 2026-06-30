use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

// ---------- /pii/mark (text-based mark) ----------

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MarkRequest {
    pub document_id: String,
    pub text: String,
    /// Optional explicit entity type — defaults server-side to
    /// `"identifier"` when None.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub entity_type: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MarkResponse {
    pub document_id: String,
    pub placeholder: String,
    pub entity_type: String,
    pub synthetic: String,
    pub total_replacements: u32,
}

// ---------- /pii/mark-rect (coordinate-based mark) ----------

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MarkRectRequest {
    pub document_id: String,
    /// 1-indexed page number.
    pub page: u32,
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MarkRectResponse {
    pub document_id: String,
    pub placeholder: String,
    pub total_replacements: u32,
}

// ---------- /pii/unmark + /pii/unmark-rect ----------

/// Either `placeholder` or `original` MUST be set; both server-side
/// and client-side helpers below enforce this.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UnmarkRequest {
    pub document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub placeholder: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub original: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UnmarkResponse {
    pub document_id: String,
    pub removed: u32,
    pub total_replacements: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UnmarkRectRequest {
    pub document_id: String,
    pub placeholder: String,
}

// UnmarkRectResponse has identical shape to UnmarkResponse — reuse.
pub type UnmarkRectResponse = UnmarkResponse;

impl IpcClient {
    /// `POST /api/pii/mark` — mark a text selection as PII.
    pub async fn mark_pii(
        &self,
        document_id: &str,
        text: &str,
        entity_type: Option<&str>,
    ) -> Result<MarkResponse, IpcError> {
        let body = MarkRequest {
            document_id: document_id.to_string(),
            text: text.to_string(),
            entity_type: entity_type.map(str::to_string),
        };
        self.post_json("/pii/mark", &body).await
    }

    /// `POST /api/pii/mark-rect` — mark a rectangular region as PII.
    pub async fn mark_pii_rect(
        &self,
        request: &MarkRectRequest,
    ) -> Result<MarkRectResponse, IpcError> {
        self.post_json("/pii/mark-rect", request).await
    }

    /// `POST /api/pii/unmark` — remove a previously-marked entity by
    /// placeholder OR original text.
    pub async fn unmark_pii(
        &self,
        request: &UnmarkRequest,
    ) -> Result<UnmarkResponse, IpcError> {
        self.post_json("/pii/unmark", request).await
    }

    /// `POST /api/pii/unmark-rect` — remove a rect-mark by placeholder.
    pub async fn unmark_pii_rect(
        &self,
        document_id: &str,
        placeholder: &str,
    ) -> Result<UnmarkRectResponse, IpcError> {
        let body = UnmarkRectRequest {
            document_id: document_id.to_string(),
            placeholder: placeholder.to_string(),
        };
        self.post_json("/pii/unmark-rect", &body).await
    }
}
