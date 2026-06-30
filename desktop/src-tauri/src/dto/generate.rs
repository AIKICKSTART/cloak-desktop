use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `GenerateRequest` (sidecar/app/routes/generate.py:30). Used
/// by all three generators (image, music, video) — they share the
/// same wire shape.
///
/// **Trust boundary (ADR-0001):** `prompt` MUST be free of raw PII —
/// the sidecar runs `_enforce_trust_boundary(prompt)` before any
/// outbound HTTP call. The desktop UI should construct prompts only
/// from synthesised context.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GenerateRequest {
    pub document_id: String,
    pub prompt: String,
}

/// Mirror of `GenerateResponse` (sidecar/app/routes/generate.py:35).
/// On success: `ok=true`, `filename` + `mime_type` set. On failure:
/// `ok=false`, `error` describes what went wrong.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GenerateResponse {
    pub ok: bool,
    #[serde(default)]
    pub filename: Option<String>,
    #[serde(default)]
    pub mime_type: Option<String>,
    #[serde(default)]
    pub error: Option<String>,
}

impl IpcClient {
    /// `POST /api/generate/image` — generate a Canvas image.
    pub async fn generate_image(
        &self,
        document_id: &str,
        prompt: &str,
    ) -> Result<GenerateResponse, IpcError> {
        self.generate("/generate/image", document_id, prompt).await
    }

    /// `POST /api/generate/music` — generate a Canvas music clip.
    pub async fn generate_music(
        &self,
        document_id: &str,
        prompt: &str,
    ) -> Result<GenerateResponse, IpcError> {
        self.generate("/generate/music", document_id, prompt).await
    }

    /// `POST /api/generate/video` — generate a Canvas video clip.
    pub async fn generate_video(
        &self,
        document_id: &str,
        prompt: &str,
    ) -> Result<GenerateResponse, IpcError> {
        self.generate("/generate/video", document_id, prompt).await
    }

    async fn generate(
        &self,
        path: &str,
        document_id: &str,
        prompt: &str,
    ) -> Result<GenerateResponse, IpcError> {
        let body = GenerateRequest {
            document_id: document_id.to_string(),
            prompt: prompt.to_string(),
        };
        self.post_json(path, &body).await
    }
}
