use serde::{Deserialize, Serialize};

/// Mirror of `DocumentRef` (sidecar/app/routes/{extract,replace,synthesize}.py).
/// Used by every POST endpoint that operates on an existing session.
///
/// Wire field is camelCase (`documentId`) so we rename here.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DocumentRef {
    pub document_id: String,
}

impl DocumentRef {
    pub fn new(document_id: impl Into<String>) -> Self {
        Self {
            document_id: document_id.into(),
        }
    }
}
