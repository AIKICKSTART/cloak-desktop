// Integration tests for the two multipart routes: /api/upload and
// /api/preview. We assert that the request reaches the right path with
// the right method; httpmock body-matching for multipart is fragile
// across content-type boundary strings, so we focus on routing +
// response decoding here.

use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::preview::PreviewResponse;
use cloak_desktop_lib::dto::upload::UploadResponse;
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

#[tokio::test]
async fn upload_posts_multipart_to_api_upload_and_decodes_response() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/upload")
                .header("authorization", format!("Bearer {TEST_TOKEN}"))
                .header_exists("content-type"); // multipart boundary varies — just exists
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-new-1",
                        "filename": "Sample.pdf",
                        "status": "uploaded",
                        "sourceFormat": "pdf",
                        "demoSlug": null
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: UploadResponse = client
        .upload(b"%PDF-1.4 fake".to_vec(), "Sample.pdf", None, None)
        .await
        .expect("upload ok");

    mock.assert_async().await;
    assert_eq!(response.document_id, "doc-new-1");
    assert_eq!(response.source_format, "pdf");
    assert_eq!(response.status, "uploaded");
    assert!(response.demo_slug.is_none());
}

#[tokio::test]
async fn upload_forwards_demo_token_header_when_provided() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/upload")
                .header("x-cloak-demo-token", "demo-secret");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-demo",
                        "filename": "Demo.docx",
                        "status": "uploaded",
                        "sourceFormat": "docx",
                        "demoSlug": "showcase"
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: UploadResponse = client
        .upload(
            b"PK fake docx".to_vec(),
            "Demo.docx",
            Some("showcase"),
            Some("demo-secret"),
        )
        .await
        .expect("upload ok");

    mock.assert_async().await;
    assert_eq!(response.demo_slug.as_deref(), Some("showcase"));
}

#[tokio::test]
async fn upload_413_when_file_exceeds_size_limit() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/upload");
            then.status(413)
                .header("content-type", "application/json")
                .body(r#"{"code":"UPLOAD_FAILED","message":"File exceeds 25MB limit"}"#);
        })
        .await;

    let client = client_for(&server);
    let error = client
        .upload(vec![0u8; 1024], "Big.pdf", None, None)
        .await
        .expect_err("expected 413");

    let message = error.to_string();
    assert!(message.contains("413"));
    assert!(message.contains("25MB"));
}

#[tokio::test]
async fn preview_posts_multipart_to_api_preview_and_decodes_classification() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/preview");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "filename": "Sample.pdf",
                        "level": "CONFIDENTIAL",
                        "entityCount": 7,
                        "highSeverityCount": 2,
                        "entityBreakdown": {"PERSON": 4, "TFN": 3},
                        "requiresRedaction": true,
                        "transformedSample": "Hello {{PERSON_1}}",
                        "replacements": [
                            {"placeholder": "{{PERSON_1}}", "entityType": "PERSON", "source": "presidio", "confidence": 0.99}
                        ],
                        "sampleTruncated": false,
                        "sourceFormat": "pdf"
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: PreviewResponse = client
        .preview_file(b"%PDF-1.4 fake".to_vec(), "Sample.pdf")
        .await
        .expect("preview ok");

    mock.assert_async().await;
    assert_eq!(response.level, "CONFIDENTIAL");
    assert!(response.requires_redaction);
    assert_eq!(response.entity_count, 7);
    assert_eq!(response.replacements.len(), 1);
    assert_eq!(response.entity_breakdown.get("TFN"), Some(&3));
}
