use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `ArtifactDto` (sidecar/app/routes/canvas.py:27).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ArtifactDto {
    pub filename: String,
    pub mime_type: String,
    pub size: u64,
    pub created_at: f64,
}

/// Mirror of `CanvasListResponse` (sidecar/app/routes/canvas.py:34).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CanvasListResponse {
    pub document_id: String,
    pub artifacts: Vec<ArtifactDto>,
    pub session_path: String,
}

/// Mirror of `WriteRequest` (sidecar/app/routes/canvas.py:40). Either
/// `content` (text) or `content_base64` (binary) MUST be set; the
/// caller-side helpers below enforce that.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CanvasWriteRequest {
    pub document_id: String,
    pub filename: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content_base64: Option<String>,
}

/// Mirror of `WriteResponse` (sidecar/app/routes/canvas.py:49).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CanvasWriteResponse {
    pub document_id: String,
    pub artifact: ArtifactDto,
}

impl IpcClient {
    /// `GET /api/canvas/{documentId}` — list session artifacts.
    pub async fn list_canvas(&self, document_id: &str) -> Result<CanvasListResponse, IpcError> {
        let path = format!("/canvas/{document_id}");
        self.get_json(&path).await
    }

    /// `POST /api/canvas/{documentId}/write` — write a text artifact.
    pub async fn write_canvas_text(
        &self,
        document_id: &str,
        filename: &str,
        content: &str,
    ) -> Result<CanvasWriteResponse, IpcError> {
        let path = format!("/canvas/{document_id}/write");
        let body = CanvasWriteRequest {
            document_id: document_id.to_string(),
            filename: filename.to_string(),
            content: Some(content.to_string()),
            content_base64: None,
        };
        self.post_json(&path, &body).await
    }

    /// `POST /api/canvas/{documentId}/write` — write a binary artifact.
    /// `content_base64` is the base64-encoded payload.
    pub async fn write_canvas_base64(
        &self,
        document_id: &str,
        filename: &str,
        content_base64: &str,
    ) -> Result<CanvasWriteResponse, IpcError> {
        let path = format!("/canvas/{document_id}/write");
        let body = CanvasWriteRequest {
            document_id: document_id.to_string(),
            filename: filename.to_string(),
            content: None,
            content_base64: Some(content_base64.to_string()),
        };
        self.post_json(&path, &body).await
    }
}
