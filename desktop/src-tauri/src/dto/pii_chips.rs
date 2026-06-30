use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `ChipRect` (sidecar/app/routes/pii_chips.py:31). Coordinates
/// are PDF-point units; the frontend scales to whatever CSS width the
/// viewer uses. `page` is 1-indexed.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ChipRect {
    pub page: u32,
    pub page_width: f64,
    pub page_height: f64,
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
    pub placeholder: String,
    pub original: String,
    pub entity_type: String,
}

/// Mirror of `ChipsResponse` (sidecar/app/routes/pii_chips.py:44).
/// `variant` is one of `"original" | "transformed" | "synthesized"`.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ChipsResponse {
    pub document_id: String,
    pub variant: String,
    pub chips: Vec<ChipRect>,
}

impl IpcClient {
    /// `GET /api/pii/chips/{documentId}/{variant}` — chip rectangles for
    /// click-to-unmark overlay.
    pub async fn get_chips(
        &self,
        document_id: &str,
        variant: &str,
    ) -> Result<ChipsResponse, IpcError> {
        let path = format!("/pii/chips/{document_id}/{variant}");
        self.get_json(&path).await
    }
}
