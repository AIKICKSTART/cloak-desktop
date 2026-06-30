// Integration tests for the three core JSON-POST routes that drive the
// session lifecycle: extract → replace → synthesize. Each takes a
// `DocumentRef` body and returns a typed response. Tests assert:
//   1. POST method.
//   2. JSON request body shape (camelCase `documentId`).
//   3. Bearer auth header forwarded.
//   4. Response body deserialises into the typed DTO with camelCase
//      wire fields landing in snake_case Rust fields.

use cloak_desktop_lib::dto::extract::ExtractResponse;
use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::replace::ReplaceResponse;
use cloak_desktop_lib::dto::synthesize::SynthesizeResponse;
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";
const DOCUMENT_ID: &str = "doc-abcdef";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

#[tokio::test]
async fn extract_posts_document_ref_and_decodes_segments() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/extract")
                .header("authorization", format!("Bearer {TEST_TOKEN}"))
                .header("content-type", "application/json")
                .json_body_partial(r#"{"documentId":"doc-abcdef"}"#);
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "status": "extracted",
                        "segments": [
                            {"segmentId": "s-1", "type": "paragraph", "text": "hello"}
                        ],
                        "formFields": [
                            {"name": "applicantName", "value": "Daniel", "entityType": "PERSON", "source": "acroform"}
                        ],
                        "sourceFormat": "pdf",
                        "demoSlug": null
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: ExtractResponse = client.extract(DOCUMENT_ID).await.expect("extract ok");

    mock.assert_async().await;
    assert_eq!(response.status, "extracted");
    assert_eq!(response.source_format, "pdf");
    assert_eq!(response.segments.len(), 1);
    assert_eq!(response.segments[0].segment_type, "paragraph");
    assert_eq!(response.form_fields[0].entity_type, "PERSON");
    assert!(response.demo_slug.is_none());
}

#[tokio::test]
async fn replace_decodes_detector_status() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/replace");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "status": "replaced",
                        "replacements": [
                            {"placeholder": "{{P_1}}", "entityType": "PERSON", "source": "presidio", "confidence": 0.99}
                        ],
                        "transformedText": "Hello {{P_1}}",
                        "sourceFormat": "pdf",
                        "llmDetector": {"ran": true, "reachable": true, "count": 3, "error": null},
                        "glinerDetector": {"ran": true, "reachable": true, "count": 4, "error": null}
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: ReplaceResponse = client.replace(DOCUMENT_ID).await.expect("replace ok");

    assert_eq!(response.status, "replaced");
    assert_eq!(response.replacements.len(), 1);
    assert!(response.llm_detector.ran);
    assert_eq!(response.llm_detector.count, 3);
    assert!(response.gliner_detector.reachable);
    assert!(response.gliner_detector.error.is_none());
}

#[tokio::test]
async fn synthesize_decodes_phi_mapper_generator() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/synthesize");
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "status": "synthesized",
                        "synthetics": [
                            {"placeholder": "{{P_1}}", "synthetic": "Sam Reed"}
                        ],
                        "synthesizedText": "Hello Sam Reed",
                        "generator": "phi_mapper"
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: SynthesizeResponse =
        client.synthesize(DOCUMENT_ID).await.expect("synthesize ok");

    assert_eq!(response.generator, "phi_mapper");
    assert_eq!(response.synthetics.len(), 1);
    assert_eq!(response.synthetics[0].synthetic, "Sam Reed");
    assert_eq!(response.synthesized_text, "Hello Sam Reed");
}

#[tokio::test]
async fn replace_422_when_document_not_extracted_yet() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/replace");
            then.status(422)
                .header("content-type", "application/json")
                .body(
                    r#"{"code":"REPLACEMENT_FAILED","message":"Document has not been extracted yet; call /api/extract first"}"#,
                );
        })
        .await;

    let client = client_for(&server);
    let error = client
        .replace(DOCUMENT_ID)
        .await
        .expect_err("expected 422");

    let message = error.to_string();
    assert!(message.contains("422"));
    assert!(message.contains("REPLACEMENT_FAILED"));
}
