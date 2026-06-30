use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::dto::ipc::{IpcClient, IpcError};

/// Variant — only `synthesized` is currently allowed by the sidecar
/// (sidecar/app/routes/preview_edit.py:16). Kept as `String` here for
/// forward compatibility.
pub type Variant = String;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct XlsxEditRequest {
    pub variant: Variant,
    /// Sheets payload — opaque structure passed through to the sidecar.
    /// Each entry is a workbook sheet description.
    pub sheets: Vec<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub filename: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DocxEditRequest {
    pub variant: Variant,
    pub text: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub filename: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PdfEditRequest {
    pub variant: Variant,
    #[serde(default)]
    pub note: String,
    /// e.g. `"comment" | "stamp"` — sidecar default is `"comment"`.
    #[serde(default = "default_kind")]
    pub kind: String,
    /// e.g. `"acrobat"` — sidecar default.
    #[serde(default = "default_tone")]
    pub tone: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub filename: Option<String>,
}

fn default_kind() -> String {
    "comment".to_string()
}

fn default_tone() -> String {
    "acrobat".to_string()
}

/// Mirror of `PreviewEditResponse` (sidecar/app/routes/preview_edit.py:39).
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PreviewEditResponse {
    pub ok: bool,
    pub filename: String,
    pub mime_type: String,
    pub size: u64,
    pub summary: String,
}

impl IpcClient {
    /// `POST /api/preview-edit/{documentId}/xlsx` — save protected
    /// XLSX edits into the synthesised workspace.
    pub async fn save_xlsx_edit(
        &self,
        document_id: &str,
        request: &XlsxEditRequest,
    ) -> Result<PreviewEditResponse, IpcError> {
        let path = format!("/preview-edit/{document_id}/xlsx");
        self.post_json(&path, request).await
    }

    /// `POST /api/preview-edit/{documentId}/docx` — save protected
    /// DOCX edits.
    pub async fn save_docx_edit(
        &self,
        document_id: &str,
        request: &DocxEditRequest,
    ) -> Result<PreviewEditResponse, IpcError> {
        let path = format!("/preview-edit/{document_id}/docx");
        self.post_json(&path, request).await
    }

    /// `POST /api/preview-edit/{documentId}/pdf` — save protected
    /// PDF edits (annotations / comments).
    pub async fn save_pdf_edit(
        &self,
        document_id: &str,
        request: &PdfEditRequest,
    ) -> Result<PreviewEditResponse, IpcError> {
        let path = format!("/preview-edit/{document_id}/pdf");
        self.post_json(&path, request).await
    }
}
