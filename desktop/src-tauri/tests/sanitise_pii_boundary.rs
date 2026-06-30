// Integration test for the Sentry sanitiser (R4 / ADR-0008).
//
// Builds a synthetic Sentry event JSON populated with PII at every
// known leaky vector, runs it through `sanitise_event_value`, and
// asserts the outbound serialised payload contains none of the PII
// markers. This is the production-shape gate that complements the
// per-rule unit tests in `pii_core::telemetry::sanitise::tests`.
//
// Why a separate integration test? It exercises the public re-export
// surface (`cloak_desktop_lib::telemetry::sanitise`) so a refactor
// that breaks the `pub use` chain fails CI immediately.

use cloak_desktop_lib::telemetry::sanitise::{sanitise_event_value, truncate_path};
use serde_json::Value;

const PII_NAME: &str = "Alex Citizen";
const PII_TFN: &str = "123 456 789";
const PII_FILE_BODY: &str = "<pdf>raw bytes with TFN 123 456 789</pdf>";

fn synthetic_event() -> Value {
    serde_json::from_str(&format!(
        r#"{{
            "event_id": "abc-1234",
            "level": "error",
            "platform": "rust",
            "release": "cloak@0.2.0",
            "environment": "production",
            "exception": {{
                "values": [{{
                    "type": "panic",
                    "value": "synthetic panic",
                    "stacktrace": {{
                        "frames": [
                            {{
                                "filename": "/Users/daniel/cloak-app/desktop/src-tauri/src/dto/upload.rs",
                                "abs_path": "C:\\Users\\daniel\\cloak-app\\desktop\\src-tauri\\src\\dto\\upload.rs",
                                "lineno": 17,
                                "vars": {{
                                    "applicant_name": "{PII_NAME}",
                                    "tfn": "{PII_TFN}",
                                    "raw_pdf": "{PII_FILE_BODY}"
                                }},
                                "context_line": "process(applicant_name);",
                                "pre_context": ["let applicant_name = \"{PII_NAME}\";"],
                                "post_context": ["return Ok(());"]
                            }}
                        ]
                    }}
                }}]
            }},
            "request": {{
                "url": "http://127.0.0.1:8080/api/canvas/doc_1/{PII_NAME} TaxReturn.pdf",
                "method": "POST",
                "data": "{PII_FILE_BODY}",
                "cookies": "name={PII_NAME}",
                "headers": {{
                    "Authorization": "Bearer secret-token-abc",
                    "X-User-Name": "{PII_NAME}"
                }}
            }},
            "breadcrumbs": [
                {{
                    "category": "http",
                    "level": "info",
                    "timestamp": "2026-05-11T00:00:00Z",
                    "data": {{
                        "url": "/upload",
                        "body": "{PII_FILE_BODY}"
                    }},
                    "message": "User {PII_NAME} uploaded a tax document"
                }}
            ],
            "extra": {{
                "auth_token": "live-secret-{PII_TFN}",
                "bearer_credential": "Bearer {PII_NAME}",
                "session_id": "session-keep"
            }},
            "user": {{
                "id": "abc",
                "username": "{PII_NAME}"
            }},
            "tags": {{
                "release": "cloak@0.2.0",
                "platform": "macos"
            }}
        }}"#
    ))
    .expect("synthetic event parses")
}

#[test]
fn outbound_payload_contains_no_pii_markers() {
    let mut event = synthetic_event();
    sanitise_event_value(&mut event);
    let serialised = serde_json::to_string(&event).expect("serialises");

    for needle in [PII_NAME, PII_TFN, PII_FILE_BODY] {
        assert!(
            !serialised.contains(needle),
            "PII leaked into outbound payload via {needle:?}\nfull payload: {serialised}"
        );
    }
}

#[test]
fn allow_listed_metadata_survives_sanitiser() {
    let mut event = synthetic_event();
    sanitise_event_value(&mut event);

    // Tags + level + release + environment + platform are allow-listed.
    assert_eq!(event["level"], "error");
    assert_eq!(event["platform"], "rust");
    assert_eq!(event["release"], "cloak@0.2.0");
    assert_eq!(event["environment"], "production");
    assert_eq!(event["tags"]["release"], "cloak@0.2.0");
    assert_eq!(event["tags"]["platform"], "macos");

    // Frame symbol info (filename truncated, lineno kept).
    let frame = &event["exception"]["values"][0]["stacktrace"]["frames"][0];
    assert_eq!(frame["filename"], "/src/dto/upload.rs");
    assert_eq!(frame["lineno"], 17);

    // Extra: secret-keyed entries dropped, innocuous ones kept.
    let extra = event["extra"].as_object().expect("extra object");
    assert!(!extra.contains_key("auth_token"));
    assert!(!extra.contains_key("bearer_credential"));
    assert_eq!(extra["session_id"], "session-keep");
}

#[test]
fn truncate_path_normalises_separators_across_platforms() {
    assert_eq!(
        truncate_path("/Users/x/src-tauri/src/foo.rs"),
        "/src/foo.rs"
    );
    assert_eq!(
        truncate_path("C:\\Users\\x\\src-tauri\\src\\foo.rs"),
        "/src/foo.rs"
    );
    assert_eq!(truncate_path("/opt/sys/lib.so"), "<user-path>");
}
