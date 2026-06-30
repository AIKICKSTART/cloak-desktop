use serde::{Deserialize, Serialize};

use crate::dto::common::DocumentRef;
use crate::dto::ipc::{IpcClient, IpcError};

/// Mirror of `SyntheticItem` (sidecar/app/routes/synthesize.py:19).
/// Pair from placeholder to its session-scoped synthetic surrogate.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SyntheticItem {
    pub placeholder: String,
    pub synthetic: String,
}

/// Mirror of `SynthesizeResponse` (sidecar/app/routes/synthesize.py:24).
///
/// `generator` is one of `"phi_mapper" | "nemotron"`. v0.2.0's primary
/// path is `phi_mapper` (offline, deterministic HMAC+Faker — zero
/// trust-boundary risk). Nemotron is reserved for future cloud-backed
/// runs gated behind explicit opt-in.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SynthesizeResponse {
    pub document_id: String,
    pub status: String,
    pub synthetics: Vec<SyntheticItem>,
    pub synthesized_text: String,
    pub generator: String,
}

impl IpcClient {
    /// `POST /api/synthesize` — produce session-scoped synthetic
    /// surrogates for every placeholder. Required after `/api/replace`.
    pub async fn synthesize(&self, document_id: &str) -> Result<SynthesizeResponse, IpcError> {
        let body = DocumentRef::new(document_id);
        self.post_json("/synthesize", &body).await
    }
}
