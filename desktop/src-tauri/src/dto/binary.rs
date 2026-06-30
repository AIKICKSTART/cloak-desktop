use crate::dto::ipc::{BinaryArtifact, IpcClient, IpcError};

impl IpcClient {
    /// `GET /api/pdf/{documentId}` — raw PDF bytes for the session.
    /// Sidecar sets `Content-Type: application/pdf`.
    pub async fn get_pdf(&self, document_id: &str) -> Result<BinaryArtifact, IpcError> {
        let path = format!("/pdf/{document_id}");
        self.get_bytes(&path).await
    }

    /// `GET /api/canvas/{documentId}/{filename}` — raw bytes for a
    /// canvas artifact. Content-Type is whatever the sidecar guesses
    /// from the filename (PDF, PNG, etc.).
    pub async fn read_canvas_artifact(
        &self,
        document_id: &str,
        filename: &str,
    ) -> Result<BinaryArtifact, IpcError> {
        let path = format!("/canvas/{document_id}/{filename}");
        self.get_bytes(&path).await
    }

    /// `GET /api/pdf-variant/{documentId}/{variant}` — rendered variant
    /// document (PDF/DOCX/XLSX bytes).
    /// `variant` is one of `"original" | "transformed" | "synthesized"`.
    pub async fn get_pdf_variant(
        &self,
        document_id: &str,
        variant: &str,
    ) -> Result<BinaryArtifact, IpcError> {
        let path = format!("/pdf-variant/{document_id}/{variant}");
        self.get_bytes(&path).await
    }
}
