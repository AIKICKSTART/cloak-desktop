// Integration tests for the canvas + chips + pii-mark IPC surface.
// Covers 8 endpoints across 3 DTO modules.

use cloak_desktop_lib::dto::canvas::{CanvasListResponse, CanvasWriteResponse};
use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::pii_chips::ChipsResponse;
use cloak_desktop_lib::dto::pii_mark::{
    MarkRectRequest, MarkRectResponse, MarkResponse, UnmarkRequest, UnmarkResponse,
};
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";
const DOCUMENT_ID: &str = "doc-abcdef";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

#[tokio::test]
async fn list_canvas_decodes_artifacts_with_session_path() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/canvas/{DOCUMENT_ID}"))
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "artifacts": [
                            {"filename": "scratch.txt", "mimeType": "text/plain", "size": 12, "createdAt": 1715472000.0}
                        ],
                        "sessionPath": "/var/sessions/doc-abcdef"
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: CanvasListResponse =
        client.list_canvas(DOCUMENT_ID).await.expect("list_canvas ok");

    assert_eq!(response.session_path, "/var/sessions/doc-abcdef");
    assert_eq!(response.artifacts.len(), 1);
    assert_eq!(response.artifacts[0].mime_type, "text/plain");
    assert_eq!(response.artifacts[0].size, 12);
}

#[tokio::test]
async fn write_canvas_text_posts_content_field_only() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/canvas/{DOCUMENT_ID}/write"))
                .json_body_partial(
                    r#"{"documentId":"doc-abcdef","filename":"note.txt","content":"hello"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "artifact": {"filename": "note.txt", "mimeType": "text/plain", "size": 5, "createdAt": 1715472000.0}
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: CanvasWriteResponse = client
        .write_canvas_text(DOCUMENT_ID, "note.txt", "hello")
        .await
        .expect("write_canvas_text ok");

    mock.assert_async().await;
    assert_eq!(response.artifact.filename, "note.txt");
    assert_eq!(response.artifact.size, 5);
}

#[tokio::test]
async fn write_canvas_base64_posts_content_base64_field_only() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path(format!("/api/canvas/{DOCUMENT_ID}/write"))
                .json_body_partial(
                    r#"{"documentId":"doc-abcdef","filename":"image.png","contentBase64":"iVBOR"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "artifact": {"filename": "image.png", "mimeType": "image/png", "size": 1024, "createdAt": 1715472000.0}
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: CanvasWriteResponse = client
        .write_canvas_base64(DOCUMENT_ID, "image.png", "iVBOR")
        .await
        .expect("write_canvas_base64 ok");

    mock.assert_async().await;
    assert_eq!(response.artifact.mime_type, "image/png");
    assert_eq!(response.artifact.size, 1024);
}

#[tokio::test]
async fn get_chips_decodes_rect_geometry() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/pii/chips/{DOCUMENT_ID}/transformed"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "variant": "transformed",
                        "chips": [
                            {
                                "page": 1,
                                "pageWidth": 595.0,
                                "pageHeight": 842.0,
                                "x0": 100.0,
                                "y0": 200.0,
                                "x1": 250.0,
                                "y1": 220.0,
                                "placeholder": "{{PERSON_1}}",
                                "original": "Alex Citizen",
                                "entityType": "PERSON"
                            }
                        ]
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: ChipsResponse = client
        .get_chips(DOCUMENT_ID, "transformed")
        .await
        .expect("get_chips ok");

    assert_eq!(response.variant, "transformed");
    assert_eq!(response.chips.len(), 1);
    let chip = &response.chips[0];
    assert_eq!(chip.page, 1);
    assert!((chip.page_width - 595.0).abs() < f64::EPSILON);
    assert_eq!(chip.entity_type, "PERSON");
    assert_eq!(chip.original, "Alex Citizen");
}

#[tokio::test]
async fn mark_pii_decodes_synthetic_and_total_replacements() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/pii/mark")
                .json_body_partial(
                    r#"{"documentId":"doc-abcdef","text":"Alex Citizen","entityType":"person"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "placeholder": "{{PERSON_1}}",
                        "entityType": "person",
                        "synthetic": "Sam Reed",
                        "totalReplacements": 5
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: MarkResponse = client
        .mark_pii(DOCUMENT_ID, "Alex Citizen", Some("person"))
        .await
        .expect("mark_pii ok");

    mock.assert_async().await;
    assert_eq!(response.placeholder, "{{PERSON_1}}");
    assert_eq!(response.synthetic, "Sam Reed");
    assert_eq!(response.total_replacements, 5);
}

#[tokio::test]
async fn mark_pii_rect_decodes_placeholder() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/pii/mark-rect");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "placeholder": "{{CUSTOM_1}}",
                        "totalReplacements": 6
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let request = MarkRectRequest {
        document_id: DOCUMENT_ID.to_string(),
        page: 1,
        x0: 100.0,
        y0: 200.0,
        x1: 250.0,
        y1: 220.0,
    };
    let response: MarkRectResponse = client
        .mark_pii_rect(&request)
        .await
        .expect("mark_pii_rect ok");

    assert_eq!(response.placeholder, "{{CUSTOM_1}}");
    assert_eq!(response.total_replacements, 6);
}

#[tokio::test]
async fn unmark_pii_by_placeholder_decodes_removed_count() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/pii/unmark")
                .json_body_partial(
                    r#"{"documentId":"doc-abcdef","placeholder":"{{PERSON_1}}"}"#,
                );
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "removed": 1,
                        "totalReplacements": 4
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let request = UnmarkRequest {
        document_id: DOCUMENT_ID.to_string(),
        placeholder: Some("{{PERSON_1}}".to_string()),
        original: None,
    };
    let response: UnmarkResponse = client
        .unmark_pii(&request)
        .await
        .expect("unmark_pii ok");

    mock.assert_async().await;
    assert_eq!(response.removed, 1);
    assert_eq!(response.total_replacements, 4);
}

#[tokio::test]
async fn unmark_pii_rect_decodes_removed_count() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/pii/unmark-rect");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "removed": 1,
                        "totalReplacements": 5
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response = client
        .unmark_pii_rect(DOCUMENT_ID, "{{CUSTOM_1}}")
        .await
        .expect("unmark_pii_rect ok");

    assert_eq!(response.removed, 1);
    assert_eq!(response.total_replacements, 5);
}
