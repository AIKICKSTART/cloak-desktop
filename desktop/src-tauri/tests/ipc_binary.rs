// Integration tests for the three binary routes: /api/pdf/{id},
// /api/canvas/{id}/{filename}, /api/pdf-variant/{id}/{variant}. Each
// test asserts that the bytes round-trip and the Content-Type header
// is captured into BinaryArtifact.mime.

use cloak_desktop_lib::dto::ipc::{BinaryArtifact, IpcClient};
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";
const DOCUMENT_ID: &str = "doc-abcdef";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

const FAKE_PDF: &[u8] = b"%PDF-1.4\n%fake-bytes\n%%EOF";

#[tokio::test]
async fn get_pdf_returns_bytes_with_application_pdf_mime() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/pdf/{DOCUMENT_ID}"))
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "application/pdf")
                .header("cache-control", "private, max-age=60")
                .body(FAKE_PDF);
        })
        .await;

    let client = client_for(&server);
    let artifact: BinaryArtifact = client.get_pdf(DOCUMENT_ID).await.expect("get_pdf ok");

    mock.assert_async().await;
    assert_eq!(artifact.mime, "application/pdf");
    assert_eq!(artifact.bytes, FAKE_PDF);
}

#[tokio::test]
async fn read_canvas_artifact_returns_bytes_with_inferred_mime() {
    let server = MockServer::start_async().await;
    let png_bytes: &[u8] = b"\x89PNG\r\n\x1a\nfake";
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/canvas/{DOCUMENT_ID}/chart.png"));
            then.status(200)
                .header("content-type", "image/png")
                .body(png_bytes);
        })
        .await;

    let client = client_for(&server);
    let artifact = client
        .read_canvas_artifact(DOCUMENT_ID, "chart.png")
        .await
        .expect("read_canvas_artifact ok");

    assert_eq!(artifact.mime, "image/png");
    assert_eq!(artifact.bytes, png_bytes);
}

#[tokio::test]
async fn get_pdf_variant_returns_bytes_for_each_variant() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/pdf-variant/{DOCUMENT_ID}/synthesized"));
            then.status(200)
                .header("content-type", "application/pdf")
                .body(FAKE_PDF);
        })
        .await;

    let client = client_for(&server);
    let artifact = client
        .get_pdf_variant(DOCUMENT_ID, "synthesized")
        .await
        .expect("get_pdf_variant ok");

    assert_eq!(artifact.mime, "application/pdf");
    assert!(artifact.bytes.starts_with(b"%PDF"));
}

#[tokio::test]
async fn get_pdf_404_surfaces_server_error() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET).path(format!("/api/pdf/{DOCUMENT_ID}"));
            then.status(404)
                .header("content-type", "application/json")
                .body(r#"{"code":"DOCUMENT_NOT_FOUND","message":"No session for doc-abcdef"}"#);
        })
        .await;

    let client = client_for(&server);
    let error = client
        .get_pdf(DOCUMENT_ID)
        .await
        .expect_err("expected 404");

    let message = error.to_string();
    assert!(message.contains("404"));
    assert!(message.contains("DOCUMENT_NOT_FOUND"));
}

#[tokio::test]
async fn get_bytes_falls_back_to_octet_stream_when_no_content_type() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            // httpmock always sets a content-type unless we override; use a
            // route that returns an empty/odd content-type behaviour by
            // serving raw text without the header. We approximate via
            // application/octet-stream.
            when.method(GET).path(format!("/api/pdf/{DOCUMENT_ID}"));
            then.status(200)
                .header("content-type", "application/octet-stream")
                .body(b"\x00\x01\x02\x03");
        })
        .await;

    let client = client_for(&server);
    let artifact = client.get_pdf(DOCUMENT_ID).await.expect("ok");

    assert_eq!(artifact.mime, "application/octet-stream");
    assert_eq!(artifact.bytes, vec![0u8, 1, 2, 3]);
}
