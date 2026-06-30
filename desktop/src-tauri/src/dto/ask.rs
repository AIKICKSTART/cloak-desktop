use futures_util::stream::Stream;
use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError, SseEvent};

/// Mirror of `AskRequest` (sidecar/app/routes/ask.py:36).
///
/// `model` selects from the curated `pi_chat.AVAILABLE_MODELS` slugs
/// returned by `/api/models`. When `None`, the sidecar resolves a
/// default. When the pi-openai-proxy is unreachable and no OpenRouter
/// fallback is configured, the SSE stream emits a `CHAT_OFFLINE` event
/// in band — there is no HTTP-error path.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AskRequest {
    pub document_id: String,
    pub question: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub model: Option<String>,
}

impl IpcClient {
    /// `POST /api/ask` — open an SSE stream of model events.
    ///
    /// Stream items include `delta` (token chunks), `tool_use_start`,
    /// `tool_use_end`, `done`, and various error events. Callers should
    /// treat any unknown `event` name as an opaque pass-through —
    /// upstream the model + tool surface evolves faster than this DTO.
    pub async fn ask(
        &self,
        request: &AskRequest,
    ) -> Result<impl Stream<Item = Result<SseEvent, IpcError>>, IpcError> {
        self.post_json_sse("/ask", request).await
    }
}
