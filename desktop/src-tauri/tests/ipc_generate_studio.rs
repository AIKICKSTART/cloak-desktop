// Integration tests for generate × 3, preview-edit × 3, and studio
// (post-no-body) endpoints.

use cloak_desktop_lib::dto::generate::GenerateResponse;
use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::preview_edit::{
    DocxEditRequest, PdfEditRequest, PreviewEditResponse, XlsxEditRequest,
};
use cloak_desktop_lib::dto::studio::StudioResponse;
use httpmock::prelude::*;
use serde_json::json;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";
const DOCUMENT_ID: &str = "doc-abcdef";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

#[tokio::test]
async fn generate_image_decodes_filename_and_mime() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/generate/image")
                .json_body_partial(
                    r#"{"documentId":"doc-abcdef","prompt":"chart"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "ok": true,
                        "filename": "chart.png",
                        "mimeType": "image/png",
                        "error": null
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: GenerateResponse = client
        .generate_image(DOCUMENT_ID, "chart")
        .await
        .expect("generate_image ok");

    mock.assert_async().await;
    assert!(response.ok);
    assert_eq!(response.filename.as_deref(), Some("chart.png"));
    assert_eq!(response.mime_type.as_deref(), Some("image/png"));
    assert!(response.error.is_none());
}

#[tokio::test]
async fn generate_music_routes_to_correct_endpoint() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/generate/music");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{"ok": true, "filename": "loop.mp3", "mimeType": "audio/mpeg"}"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: GenerateResponse = client
        .generate_music(DOCUMENT_ID, "lo-fi loop")
        .await
        .expect("generate_music ok");

    mock.assert_async().await;
    assert_eq!(response.mime_type.as_deref(), Some("audio/mpeg"));
}

#[tokio::test]
async fn generate_video_surfaces_error_field_on_failure() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/generate/video");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{"ok": false, "error": "MiniMax timeout"}"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: GenerateResponse = client
        .generate_video(DOCUMENT_ID, "intro clip")
        .await
        .expect("generate_video ok");

    assert!(!response.ok);
    assert_eq!(response.error.as_deref(), Some("MiniMax timeout"));
    assert!(response.filename.is_none());
}

#[tokio::test]
async fn save_xlsx_edit_routes_with_path_document_id() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/preview-edit/{DOCUMENT_ID}/xlsx"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "ok": true,
                        "filename": "cloak_preview_edited_workbook.xlsx",
                        "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "size": 16384,
                        "summary": "Updated Synthesized preview"
                    }"#,
                );
        })
        .await;

    let request = XlsxEditRequest {
        variant: "synthesized".to_string(),
        sheets: vec![json!({"name": "Summary", "rows": []})],
        filename: None,
    };
    let client = client_for(&server);
    let response: PreviewEditResponse = client
        .save_xlsx_edit(DOCUMENT_ID, &request)
        .await
        .expect("save_xlsx_edit ok");

    mock.assert_async().await;
    assert!(response.ok);
    assert!(response.filename.ends_with(".xlsx"));
    assert_eq!(response.size, 16384);
}

#[tokio::test]
async fn save_docx_edit_decodes_summary() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/preview-edit/{DOCUMENT_ID}/docx"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "ok": true,
                        "filename": "out.docx",
                        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        "size": 8192,
                        "summary": "DOCX written"
                    }"#,
                );
        })
        .await;

    let request = DocxEditRequest {
        variant: "synthesized".to_string(),
        text: "Hello".to_string(),
        filename: Some("out.docx".to_string()),
    };
    let client = client_for(&server);
    let response: PreviewEditResponse = client
        .save_docx_edit(DOCUMENT_ID, &request)
        .await
        .expect("save_docx_edit ok");

    assert_eq!(response.filename, "out.docx");
    assert_eq!(response.summary, "DOCX written");
}

#[tokio::test]
async fn save_pdf_edit_sends_kind_and_tone_fields() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/preview-edit/{DOCUMENT_ID}/pdf"))
                .json_body_partial(
                    r#"{"variant":"synthesized","note":"check","kind":"comment","tone":"acrobat"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "ok": true,
                        "filename": "annotated.pdf",
                        "mimeType": "application/pdf",
                        "size": 4096,
                        "summary": "PDF annotated"
                    }"#,
                );
        })
        .await;

    let request = PdfEditRequest {
        variant: "synthesized".to_string(),
        note: "check".to_string(),
        kind: "comment".to_string(),
        tone: "acrobat".to_string(),
        filename: None,
    };
    let client = client_for(&server);
    let response: PreviewEditResponse = client
        .save_pdf_edit(DOCUMENT_ID, &request)
        .await
        .expect("save_pdf_edit ok");

    mock.assert_async().await;
    assert_eq!(response.filename, "annotated.pdf");
}

#[tokio::test]
async fn run_studio_action_posts_with_no_body() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/studio/{DOCUMENT_ID}/excel-model"))
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "ok": true,
                        "filename": "model.xlsx",
                        "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "size": 12288,
                        "summary": "Created protected output from synthesized data: model.xlsx"
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: StudioResponse = client
        .run_studio_action(DOCUMENT_ID, "excel-model")
        .await
        .expect("run_studio_action ok");

    mock.assert_async().await;
    assert!(response.ok);
    assert_eq!(response.filename, "model.xlsx");
    assert!(response.summary.contains("synthesized"));
}
