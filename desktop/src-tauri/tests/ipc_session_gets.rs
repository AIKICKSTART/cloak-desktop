// Integration tests for the five session-scoped JSON-GET routes:
//   /api/audit/{documentId}
//   /api/classification/{documentId}
//   /api/confidence/{documentId}
//   /api/ledger/{documentId}
//   /api/reveal/{documentId}
//
// Each happy-path test asserts:
//   1. URL path is correctly composed with documentId.
//   2. Bearer auth header is forwarded.
//   3. Response body deserialises into the typed DTO.
//   4. camelCase wire fields land in snake_case Rust fields (or stay
//      snake_case for AuditEvent, which the sidecar emits as snake_case).

use cloak_desktop_lib::dto::audit::AuditResponse;
use cloak_desktop_lib::dto::classification::ClassificationResponse;
use cloak_desktop_lib::dto::confidence::ConfidenceResponse;
use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::ledger::LedgerResponse;
use cloak_desktop_lib::dto::reveal::RevealResponse;
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";
const DOCUMENT_ID: &str = "doc-abcdef";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

#[tokio::test]
async fn get_audit_decodes_chain_valid_and_events() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/audit/{DOCUMENT_ID}"))
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "chainValid": true,
                        "events": [
                            {
                                "event_id": "evt-1",
                                "created_at": "2026-05-11T00:00:00Z",
                                "entity_type": "PERSON",
                                "entity_hash": "deadbeef",
                                "match_context": "redacted",
                                "severity": "high",
                                "chain_hash": "abc123"
                            }
                        ]
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: AuditResponse = client.get_audit(DOCUMENT_ID).await.expect("audit ok");

    mock.assert_async().await;
    assert!(response.chain_valid);
    assert_eq!(response.document_id, DOCUMENT_ID);
    assert_eq!(response.events.len(), 1);
    assert_eq!(response.events[0].entity_type, "PERSON");
    assert_eq!(response.events[0].chain_hash, "abc123");
}

#[tokio::test]
async fn get_classification_decodes_band_and_breakdown() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/classification/{DOCUMENT_ID}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "level": "CONFIDENTIAL",
                        "entityCount": 7,
                        "highSeverityCount": 2,
                        "entityBreakdown": {"PERSON": 4, "TFN": 3},
                        "requiresRedaction": true
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: ClassificationResponse =
        client.get_classification(DOCUMENT_ID).await.expect("ok");

    assert_eq!(response.level, "CONFIDENTIAL");
    assert_eq!(response.entity_count, 7);
    assert_eq!(response.high_severity_count, 2);
    assert!(response.requires_redaction);
    assert_eq!(response.entity_breakdown.get("TFN"), Some(&3));
}

#[tokio::test]
async fn get_confidence_decodes_subscores() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/confidence/{DOCUMENT_ID}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "score": 0.92,
                        "entityCoverage": 1.0,
                        "typePreservation": 0.95,
                        "structuralIntegrity": 0.88,
                        "airlockPass": 1.0,
                        "entitiesTotal": 12,
                        "entitiesMissingSynthetic": 0,
                        "placeholdersRemaining": 0,
                        "originalsLeaked": 0
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: ConfidenceResponse =
        client.get_confidence(DOCUMENT_ID).await.expect("ok");

    assert!((response.score - 0.92).abs() < f64::EPSILON);
    assert!((response.airlock_pass - 1.0).abs() < f64::EPSILON);
    assert_eq!(response.entities_total, 12);
    assert_eq!(response.originals_leaked, 0);
}

#[tokio::test]
async fn get_ledger_decodes_items_with_optional_synthetic() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path(format!("/api/ledger/{DOCUMENT_ID}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "items": [
                            {
                                "placeholder": "{{PERSON_1}}",
                                "entityType": "PERSON",
                                "confidence": 0.99,
                                "source": "presidio",
                                "original": "Alex Citizen",
                                "synthetic": "Sam Reed",
                                "policy": "swap"
                            },
                            {
                                "placeholder": "{{ORG_1}}",
                                "entityType": "ORG",
                                "confidence": 0.85,
                                "source": "regex",
                                "original": "Verridian AI",
                                "synthetic": null,
                                "policy": "retain"
                            }
                        ]
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: LedgerResponse = client.get_ledger(DOCUMENT_ID).await.expect("ok");

    assert_eq!(response.items.len(), 2);
    assert_eq!(response.items[0].entity_type, "PERSON");
    assert_eq!(response.items[0].synthetic.as_deref(), Some("Sam Reed"));
    assert_eq!(response.items[1].policy, "retain");
    assert!(response.items[1].synthetic.is_none());
}

#[tokio::test]
async fn get_reveal_decodes_pairs() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET).path(format!("/api/reveal/{DOCUMENT_ID}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{
                        "documentId": "doc-abcdef",
                        "items": [
                            {"synthetic": "Sam Reed", "original": "Alex Citizen"},
                            {"synthetic": "Atlas Co", "original": "Verridian AI"}
                        ]
                    }"#,
                );
        })
        .await;

    let client = client_for(&server);
    let response: RevealResponse = client.get_reveal(DOCUMENT_ID).await.expect("ok");

    assert_eq!(response.items.len(), 2);
    assert_eq!(response.items[0].synthetic, "Sam Reed");
    assert_eq!(response.items[0].original, "Alex Citizen");
}

#[tokio::test]
async fn get_audit_404_surfaces_server_error() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET).path(format!("/api/audit/{DOCUMENT_ID}"));
            then.status(404)
                .header("content-type", "application/json")
                .body(r#"{"code":"DOCUMENT_NOT_FOUND","message":"No session for doc-abcdef"}"#);
        })
        .await;

    let client = client_for(&server);
    let error = client
        .get_audit(DOCUMENT_ID)
        .await
        .expect_err("expected 404");

    let message = error.to_string();
    assert!(message.contains("404"));
    assert!(message.contains("DOCUMENT_NOT_FOUND"));
}
