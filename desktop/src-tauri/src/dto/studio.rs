use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `StudioResponse` (sidecar/app/routes/studio.py:20).
/// Identical shape to `PreviewEditResponse` — kept distinct for clarity
/// at the API boundary; refactor to a shared type if both endpoints
/// continue to align.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StudioResponse {
    pub ok: bool,
    pub filename: String,
    pub mime_type: String,
    pub size: u64,
    pub summary: String,
}

/// Action whitelist (sidecar/app/routes/studio.py:17). Any other value
/// returns 400 from the sidecar.
pub const ALLOWED_ACTIONS: [&str; 4] =
    ["excel-model", "word-pack", "pdf-export", "data-email"];

impl IpcClient {
    /// `POST /api/studio/{documentId}/{action}` — run a local-only
    /// document studio action against the synthesised workspace.
    /// Body is empty; path params carry both ids.
    pub async fn run_studio_action(
        &self,
        document_id: &str,
        action: &str,
    ) -> Result<StudioResponse, IpcError> {
        let path = format!("/studio/{document_id}/{action}");
        self.post_no_body(&path).await
    }
}
