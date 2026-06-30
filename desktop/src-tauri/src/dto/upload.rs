use serde::{Deserialize, Serialize};

use crate::dto::ipc::{IpcClient, IpcError, MultipartUpload};

/// Mirror of `UploadResponse` (sidecar/app/routes/upload.py:23).
///
/// `source_format` is one of `"pdf" | "docx" | "xlsx"`. `demo_slug` is
/// set when the upload was authorised via the demo-token path rather
/// than the local API bearer.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct UploadResponse {
    pub document_id: String,
    pub filename: String,
    pub status: String,
    pub source_format: String,
    #[serde(default)]
    pub demo_slug: Option<String>,
}

/// MIME types the sidecar accepts. Cloak validates by extension server
/// side, but we set an accurate Content-Type for the multipart part so
/// any intermediate proxy logs see the right type.
fn mime_for_filename(filename: &str) -> &'static str {
    let lower = filename.to_lowercase();
    if lower.ends_with(".pdf") {
        "application/pdf"
    } else if lower.ends_with(".docx") {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    } else if lower.ends_with(".xlsx") {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    } else {
        "application/octet-stream"
    }
}

impl IpcClient {
    /// `POST /api/upload` (multipart) — create a session from an
    /// uploaded `.pdf` / `.docx` / `.xlsx`.
    ///
    /// `demo_slug` is forwarded as a Form field; `demo_token` becomes
    /// the `X-Cloak-Demo-Token` header (sidecar uses it as an
    /// alternative to bearer auth for demo flows).
    pub async fn upload(
        &self,
        bytes: Vec<u8>,
        filename: &str,
        demo_slug: Option<&str>,
        demo_token: Option<&str>,
    ) -> Result<UploadResponse, IpcError> {
        let mut form_fields: Vec<(String, String)> = Vec::new();
        if let Some(slug) = demo_slug {
            form_fields.push(("demo_slug".into(), slug.into()));
        }
        let mut extra_headers: Vec<(String, String)> = Vec::new();
        if let Some(token) = demo_token {
            extra_headers.push(("X-Cloak-Demo-Token".into(), token.into()));
        }
        let upload = MultipartUpload {
            file_field: "file".into(),
            bytes,
            filename: filename.into(),
            mime: mime_for_filename(filename).into(),
            form_fields,
            extra_headers,
        };
        self.post_multipart("/upload", upload).await
    }
}

#[cfg(test)]
mod tests {
    use super::mime_for_filename;

    #[test]
    fn pdf_extension_maps_to_application_pdf() {
        assert_eq!(mime_for_filename("Sample.pdf"), "application/pdf");
    }

    #[test]
    fn docx_extension_maps_to_office_word_mime() {
        assert!(mime_for_filename("X.docx").contains("wordprocessingml"));
    }

    #[test]
    fn xlsx_extension_maps_to_office_excel_mime() {
        assert!(mime_for_filename("X.xlsx").contains("spreadsheetml"));
    }

    #[test]
    fn unknown_extension_falls_back_to_octet_stream() {
        assert_eq!(mime_for_filename("X.bin"), "application/octet-stream");
    }
}
