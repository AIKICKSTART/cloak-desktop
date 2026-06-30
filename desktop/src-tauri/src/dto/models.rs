use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of the sidecar's `ModelInfo` (sidecar/app/routes/models.py:18).
/// `id` is the stable `provider:model` slug the frontend sends through
/// `/api/ask`. Field names match the sidecar's pydantic model exactly so
/// serde derivations compose without rename attributes.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ModelInfo {
    pub id: String,
    pub label: String,
    pub provider: String,
    pub model: String,
}

/// Mirror of the sidecar's `ModelsResponse` (sidecar/app/routes/models.py:25).
/// `piAvailable` is camelCase on the wire — pydantic emitted it that way —
/// so we rename here.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ModelsResponse {
    pub models: Vec<ModelInfo>,
    #[serde(rename = "piAvailable")]
    pub pi_available: bool,
}

impl IpcClient {
    /// `GET /api/models` → curated chat-model dropdown + Pi availability.
    pub async fn list_models(&self) -> Result<ModelsResponse, IpcError> {
        self.get_json("/models").await
    }
}
