use futures_util::StreamExt;
use tauri::ipc::Channel;
use tauri::State;

use crate::commands::base_url::{compose_base_url, SidecarPort};
use crate::commands::sidecar::ManagedSidecar;
use crate::dto::ask::AskRequest;
use crate::dto::audit::AuditResponse;
use crate::dto::canvas::{CanvasListResponse, CanvasWriteResponse};
use crate::dto::classification::ClassificationResponse;
use crate::dto::confidence::ConfidenceResponse;
use crate::dto::extract::ExtractResponse;
use crate::dto::generate::GenerateResponse;
use crate::dto::ipc::{BinaryArtifact, IpcClient, SseEvent};
use crate::dto::ledger::LedgerResponse;
use crate::dto::models::ModelsResponse;
use crate::dto::pii_chips::ChipsResponse;
use crate::dto::pii_mark::{
    MarkRectRequest, MarkRectResponse, MarkResponse, UnmarkRectResponse, UnmarkRequest,
    UnmarkResponse,
};
use crate::dto::preview::PreviewResponse;
use crate::dto::preview_edit::{
    DocxEditRequest, PdfEditRequest, PreviewEditResponse, XlsxEditRequest,
};
use crate::dto::replace::ReplaceResponse;
use crate::dto::reveal::RevealResponse;
use crate::dto::studio::StudioResponse;
use crate::dto::synthesize::SynthesizeResponse;
use crate::dto::upload::UploadResponse;

/// Build an `IpcClient` from Tauri state. All commands in this module
/// share the same construction shape — port from `SidecarPort`, token
/// from `ManagedSidecar` — so it lives behind one helper.
fn build_client(
    port: &State<'_, SidecarPort>,
    sidecar: &State<'_, ManagedSidecar>,
) -> Result<IpcClient, String> {
    let base_url = compose_base_url(port.inner().0);
    let token = sidecar
        .current_token()
        .ok_or_else(|| "Sidecar token not yet available".to_string())?;
    Ok(IpcClient::new(base_url, token))
}

/// `GET /api/models` — curated chat-model dropdown.
#[tauri::command]
pub async fn list_models(
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ModelsResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .list_models()
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/audit/{documentId}` — audit chain + events for a session.
#[tauri::command]
pub async fn get_audit(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<AuditResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_audit(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/classification/{documentId}` — sensitivity classification.
#[tauri::command]
pub async fn get_classification(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ClassificationResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_classification(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/confidence/{documentId}` — SCS breakdown.
#[tauri::command]
pub async fn get_confidence(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ConfidenceResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_confidence(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/ledger/{documentId}` — placeholder-to-synthetic ledger.
#[tauri::command]
pub async fn get_ledger(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<LedgerResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_ledger(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/reveal/{documentId}` — synthetic→original map.
#[tauri::command]
pub async fn get_reveal(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<RevealResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_reveal(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/extract` — run format-aware extraction on a session.
#[tauri::command]
pub async fn extract(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ExtractResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .extract(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/replace` — run replacement pipeline on the session.
#[tauri::command]
pub async fn replace(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ReplaceResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .replace(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/synthesize` — emit session-scoped synthetic surrogates.
#[tauri::command]
pub async fn synthesize(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<SynthesizeResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .synthesize(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/canvas/{documentId}` — list session artifacts.
#[tauri::command]
pub async fn list_canvas(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<CanvasListResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .list_canvas(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/canvas/{documentId}/write` — write a text artifact.
#[tauri::command]
pub async fn write_canvas_text(
    document_id: String,
    filename: String,
    content: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<CanvasWriteResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .write_canvas_text(&document_id, &filename, &content)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/canvas/{documentId}/write` — write a base64-encoded
/// binary artifact.
#[tauri::command]
pub async fn write_canvas_base64(
    document_id: String,
    filename: String,
    content_base64: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<CanvasWriteResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .write_canvas_base64(&document_id, &filename, &content_base64)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/pii/chips/{documentId}/{variant}` — chip rectangles.
#[tauri::command]
pub async fn get_chips(
    document_id: String,
    variant: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<ChipsResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_chips(&document_id, &variant)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/pii/mark` — mark a text selection as PII.
#[tauri::command]
pub async fn mark_pii(
    document_id: String,
    text: String,
    entity_type: Option<String>,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<MarkResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .mark_pii(&document_id, &text, entity_type.as_deref())
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/pii/mark-rect` — mark a rectangular region as PII.
#[tauri::command]
pub async fn mark_pii_rect(
    request: MarkRectRequest,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<MarkRectResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .mark_pii_rect(&request)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/pii/unmark` — remove a previously-marked entity.
#[tauri::command]
pub async fn unmark_pii(
    request: UnmarkRequest,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<UnmarkResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .unmark_pii(&request)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/pii/unmark-rect` — remove a rect-mark by placeholder.
#[tauri::command]
pub async fn unmark_pii_rect(
    document_id: String,
    placeholder: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<UnmarkRectResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .unmark_pii_rect(&document_id, &placeholder)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/generate/image` — generate a Canvas image.
#[tauri::command]
pub async fn generate_image(
    document_id: String,
    prompt: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<GenerateResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .generate_image(&document_id, &prompt)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/generate/music` — generate a Canvas music clip.
#[tauri::command]
pub async fn generate_music(
    document_id: String,
    prompt: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<GenerateResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .generate_music(&document_id, &prompt)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/generate/video` — generate a Canvas video clip.
#[tauri::command]
pub async fn generate_video(
    document_id: String,
    prompt: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<GenerateResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .generate_video(&document_id, &prompt)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/preview-edit/{documentId}/xlsx` — save protected XLSX edit.
#[tauri::command]
pub async fn save_xlsx_edit(
    document_id: String,
    request: XlsxEditRequest,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<PreviewEditResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .save_xlsx_edit(&document_id, &request)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/preview-edit/{documentId}/docx` — save protected DOCX edit.
#[tauri::command]
pub async fn save_docx_edit(
    document_id: String,
    request: DocxEditRequest,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<PreviewEditResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .save_docx_edit(&document_id, &request)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/preview-edit/{documentId}/pdf` — save protected PDF edit.
#[tauri::command]
pub async fn save_pdf_edit(
    document_id: String,
    request: PdfEditRequest,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<PreviewEditResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .save_pdf_edit(&document_id, &request)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/studio/{documentId}/{action}` — run a local-only studio
/// action against the synthesised workspace.
#[tauri::command]
pub async fn run_studio_action(
    document_id: String,
    action: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<StudioResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .run_studio_action(&document_id, &action)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/upload` (multipart) — create a session from an uploaded
/// PDF/DOCX/XLSX. `bytes` is sent as the `file` Form part.
#[tauri::command]
pub async fn upload_document(
    bytes: Vec<u8>,
    filename: String,
    demo_slug: Option<String>,
    demo_token: Option<String>,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<UploadResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .upload(bytes, &filename, demo_slug.as_deref(), demo_token.as_deref())
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/preview` (multipart) — ephemeral classification preview.
#[tauri::command]
pub async fn preview_document(
    bytes: Vec<u8>,
    filename: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<PreviewResponse, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .preview_file(bytes, &filename)
        .await
        .map_err(|error| error.to_string())
}

/// `POST /api/ask` (SSE) — stream model events through the Tauri
/// `Channel` to the frontend. Each event becomes an `SseEvent` payload
/// with `event` (optional name) + `data` (typically JSON).
///
/// Resolves once the stream closes cleanly; rejects on transport
/// errors or non-2xx initial response (sidecar returns 200 even for
/// in-band errors per ask.py:48 — those become events, not errors).
#[tauri::command]
pub async fn ask_stream(
    request: AskRequest,
    on_event: Channel<SseEvent>,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<(), String> {
    let client = build_client(&port, &sidecar)?;
    let stream = client
        .ask(&request)
        .await
        .map_err(|error| error.to_string())?;
    futures_util::pin_mut!(stream);
    while let Some(event_result) = stream.next().await {
        let event = event_result.map_err(|error| error.to_string())?;
        on_event
            .send(event)
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

/// `GET /api/pdf/{documentId}` — raw PDF bytes for the session.
#[tauri::command]
pub async fn get_pdf(
    document_id: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<BinaryArtifact, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_pdf(&document_id)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/canvas/{documentId}/{filename}` — raw bytes for a canvas
/// artifact.
#[tauri::command]
pub async fn read_canvas_artifact(
    document_id: String,
    filename: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<BinaryArtifact, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .read_canvas_artifact(&document_id, &filename)
        .await
        .map_err(|error| error.to_string())
}

/// `GET /api/pdf-variant/{documentId}/{variant}` — rendered variant
/// document bytes.
#[tauri::command]
pub async fn get_pdf_variant(
    document_id: String,
    variant: String,
    port: State<'_, SidecarPort>,
    sidecar: State<'_, ManagedSidecar>,
) -> Result<BinaryArtifact, String> {
    let client = build_client(&port, &sidecar)?;
    client
        .get_pdf_variant(&document_id, &variant)
        .await
        .map_err(|error| error.to_string())
}
