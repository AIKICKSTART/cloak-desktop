//! Sentry payload sanitiser — bit-level enforcement of ADR-0008.
//!
//! Operates on `serde_json::Value` rather than the strongly-typed
//! `sentry::protocol::Event`. Two reasons:
//!
//! 1. Decouples the trust-boundary gate from the Sentry SDK version.
//!    A new `Event` field added in a future SDK release is not
//!    automatically allow-listed — it travels through the sanitiser
//!    untouched, then we either explicitly add a strip rule for it or
//!    let it through with a code review.
//!
//! 2. Tests don't need a Sentry runtime. We can build a JSON event
//!    by hand, run it through the sanitiser, and assert no PII
//!    survives — pure logic, no network, no SDK init.

use once_cell::sync::Lazy;
use regex::Regex;
use serde_json::{Map, Value};

static SECRET_KEY_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)(token|secret|password|credential|bearer|api[-_ ]?key|^key$|_key$|^key_)")
        .expect("sanitiser secret-key regex compiles")
});

/// Truncate a filesystem path so it starts at the first `/src/` (or
/// `\src\` on Windows) segment. Falls back to `<user-path>` when no
/// `/src/` segment is present — that case usually means the path is
/// inside `target/` or a system library directory, neither of which
/// should ever cross to telemetry as-is.
pub fn truncate_path(path: &str) -> String {
    let normalised = path.replace('\\', "/");
    if let Some(idx) = normalised.find("/src/") {
        normalised[idx..].to_string()
    } else if normalised.contains(".rs") || normalised.contains(".ts") || normalised.contains(".tsx") {
        // Source path that didn't pass through `/src/` (e.g. examples
        // or workspace member roots). Keep just the filename.
        normalised
            .rsplit('/')
            .next()
            .map(|tail| format!("/{tail}"))
            .unwrap_or_else(|| "<user-path>".to_string())
    } else {
        "<user-path>".to_string()
    }
}

/// Apply the full ADR-0008 strip rules to a parsed Sentry event.
/// Mutates `value` in place — caller serialises after.
pub fn sanitise_event_value(value: &mut Value) {
    let Value::Object(map) = value else {
        return;
    };

    sanitise_request(map);
    sanitise_exception(map);
    sanitise_breadcrumbs(map);
    strip_secret_keys(map.get_mut("extra"));
    sanitise_contexts(map);
    map.remove("user");
}

fn sanitise_request(map: &mut Map<String, Value>) {
    let Some(Value::Object(request)) = map.get_mut("request") else {
        return;
    };
    request.insert("data".into(), Value::Null);
    request.insert("cookies".into(), Value::Null);
    request.insert("headers".into(), Value::Object(Map::new()));
    if let Some(Value::String(url)) = request.get("url") {
        let cleaned = sanitise_url(url);
        request.insert("url".into(), Value::String(cleaned));
    }
}

/// Strip user-controlled content from a request URL before it crosses
/// the trust boundary. Sidecar routes embed uploaded-document filenames
/// in deep path segments (e.g. `/api/canvas/{id}/{filename}`), and
/// real-world filenames routinely carry PII. Keep the scheme +
/// authority + the two leading route segments (`/api/<route>`), redact
/// everything deeper, and drop query/fragment entirely.
fn sanitise_url(url: &str) -> String {
    let base = url.split(['?', '#']).next().unwrap_or("");
    let (origin, path) = match base.find("://") {
        Some(idx) => {
            let after = &base[idx + 3..];
            match after.find('/') {
                Some(slash) => base.split_at(idx + 3 + slash),
                None => (base, ""),
            }
        }
        None => ("", base),
    };
    let mut kept = String::new();
    for (index, segment) in path.split('/').filter(|s| !s.is_empty()).enumerate() {
        kept.push('/');
        if index < 2 {
            kept.push_str(segment);
        } else {
            kept.push_str("<redacted>");
        }
    }
    format!("{origin}{kept}")
}

fn sanitise_exception(map: &mut Map<String, Value>) {
    let Some(Value::Object(exception_root)) = map.get_mut("exception") else {
        return;
    };
    let Some(Value::Array(values)) = exception_root.get_mut("values") else {
        return;
    };
    for exception in values {
        let Value::Object(exception_obj) = exception else {
            continue;
        };
        let Some(Value::Object(stacktrace)) = exception_obj.get_mut("stacktrace") else {
            continue;
        };
        let Some(Value::Array(frames)) = stacktrace.get_mut("frames") else {
            continue;
        };
        for frame in frames {
            let Value::Object(frame_obj) = frame else {
                continue;
            };
            for path_key in ["filename", "abs_path"] {
                if let Some(Value::String(path)) = frame_obj.get(path_key) {
                    let truncated = truncate_path(path);
                    frame_obj.insert(path_key.into(), Value::String(truncated));
                }
            }
            // Stack-frame locals are the highest-volume PII vector.
            // Clear them entirely; the panic message + frame symbol
            // alone are enough to triage in production.
            frame_obj.insert("vars".into(), Value::Object(Map::new()));
            // pre_context / post_context can leak source-line content
            // for paths we kept (the `/src/`-rooted ones). Drop both.
            frame_obj.remove("pre_context");
            frame_obj.remove("post_context");
            frame_obj.remove("context_line");
        }
    }
}

fn sanitise_breadcrumbs(map: &mut Map<String, Value>) {
    let Some(Value::Array(crumbs)) = map.get_mut("breadcrumbs") else {
        return;
    };
    for crumb in crumbs {
        let Value::Object(crumb_obj) = crumb else {
            continue;
        };
        crumb_obj.insert("data".into(), Value::Object(Map::new()));
        // Free-form messages can contain PII verbatim ("user uploaded
        // tax document for Daniel..."). Replace with a fixed marker
        // so the breadcrumb's category + timestamp still telegraph the
        // sequence of events.
        crumb_obj.insert("message".into(), Value::String("<scrubbed>".into()));
    }
}

fn sanitise_contexts(map: &mut Map<String, Value>) {
    let Some(Value::Object(contexts)) = map.get_mut("contexts") else {
        return;
    };
    for (_, context_value) in contexts.iter_mut() {
        if let Value::Object(context_map) = context_value {
            context_map.retain(|key, _| !SECRET_KEY_RE.is_match(key));
        }
    }
}

fn strip_secret_keys(value: Option<&mut Value>) {
    let Some(Value::Object(map)) = value else {
        return;
    };
    map.retain(|key, _| !SECRET_KEY_RE.is_match(key));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn truncate_path_starts_at_src() {
        let input = "/Users/daniel/Desktop/cloak-app/desktop/src-tauri/src/lib.rs";
        assert_eq!(truncate_path(input), "/src/lib.rs");
    }

    #[test]
    fn truncate_path_normalises_windows_separators() {
        let input = "C:\\Users\\daniel\\Desktop\\cloak-app\\desktop\\src-tauri\\src\\commands\\sidecar.rs";
        assert_eq!(truncate_path(input), "/src/commands/sidecar.rs");
    }

    #[test]
    fn truncate_path_falls_back_when_no_src_segment() {
        let input = "/opt/lib/something.so";
        assert_eq!(truncate_path(input), "<user-path>");
    }

    #[test]
    fn truncate_path_keeps_filename_for_orphan_source_path() {
        let input = "/Users/daniel/scratch/example.rs";
        assert_eq!(truncate_path(input), "/example.rs");
    }

    #[test]
    fn secret_key_regex_matches_canonical_names() {
        for needle in [
            "API_TOKEN",
            "auth_secret",
            "password",
            "Bearer",
            "credential_set",
            "api_key",
            "API-KEY",
            "key",
            "secret_key",
            "key_",
        ] {
            assert!(
                SECRET_KEY_RE.is_match(needle),
                "secret regex should match {needle:?}"
            );
        }
    }

    #[test]
    fn secret_key_regex_does_not_match_innocuous_names() {
        for needle in [
            "session_id",
            "request_id",
            "level",
            "logger",
            "platform",
            "environment",
        ] {
            assert!(
                !SECRET_KEY_RE.is_match(needle),
                "secret regex should NOT match {needle:?}"
            );
        }
    }

    fn parse(json: &str) -> Value {
        serde_json::from_str(json).expect("test fixture parses")
    }

    #[test]
    fn sanitise_clears_request_body_and_cookies() {
        let mut event = parse(
            r#"{
                "request": {
                    "url": "http://127.0.0.1:8080/api/upload",
                    "data": "raw PDF bytes containing TFN 123 456 789",
                    "cookies": "session=secret-cookie",
                    "headers": {"Authorization": "Bearer abc"}
                }
            }"#,
        );
        sanitise_event_value(&mut event);
        let request = &event["request"];
        assert!(request["data"].is_null());
        assert!(request["cookies"].is_null());
        assert!(request["headers"].as_object().expect("headers").is_empty());
        // Two-segment route paths survive untouched (no user content).
        assert_eq!(request["url"], "http://127.0.0.1:8080/api/upload");
    }

    #[test]
    fn sanitise_redacts_filename_segments_in_request_url() {
        let mut event = parse(
            r#"{
                "request": {
                    "url": "http://127.0.0.1:8080/api/canvas/doc_abc123/Alex Citizen TaxReturn.pdf"
                }
            }"#,
        );
        sanitise_event_value(&mut event);
        let url = event["request"]["url"].as_str().expect("url string");
        assert_eq!(url, "http://127.0.0.1:8080/api/canvas/<redacted>/<redacted>");
        assert!(!url.contains("Alex Citizen"), "filename PII survived: {url}");
    }

    #[test]
    fn sanitise_drops_request_url_query_and_fragment() {
        let mut event = parse(
            r#"{
                "request": {
                    "url": "http://127.0.0.1:8080/api/upload?filename=Alex%20Citizen.pdf#frag"
                }
            }"#,
        );
        sanitise_event_value(&mut event);
        assert_eq!(event["request"]["url"], "http://127.0.0.1:8080/api/upload");
    }

    #[test]
    fn sanitise_url_handles_relative_paths() {
        assert_eq!(
            sanitise_url("/api/pdf-variant/doc_1/transformed"),
            "/api/pdf-variant/<redacted>/<redacted>"
        );
        assert_eq!(sanitise_url("/api/upload"), "/api/upload");
        assert_eq!(sanitise_url("http://127.0.0.1:8080"), "http://127.0.0.1:8080");
    }

    #[test]
    fn sanitise_clears_stack_frame_locals_and_truncates_paths() {
        let mut event = parse(
            r#"{
                "exception": {
                    "values": [{
                        "type": "panic",
                        "value": "synthetic panic",
                        "stacktrace": {
                            "frames": [{
                                "filename": "/Users/daniel/Desktop/cloak-app/desktop/src-tauri/src/lib.rs",
                                "abs_path": "C:\\Users\\daniel\\Desktop\\cloak-app\\desktop\\src-tauri\\src\\lib.rs",
                                "lineno": 42,
                                "vars": {"pii": "Alex Citizen TFN 123 456 789"},
                                "pre_context": ["let pii = \"...\""],
                                "context_line": "panic!(pii);",
                                "post_context": ["// after"]
                            }]
                        }
                    }]
                }
            }"#,
        );
        sanitise_event_value(&mut event);
        let frame = &event["exception"]["values"][0]["stacktrace"]["frames"][0];
        assert_eq!(frame["filename"], "/src/lib.rs");
        assert_eq!(frame["abs_path"], "/src/lib.rs");
        assert!(frame["vars"].as_object().expect("vars").is_empty());
        assert!(frame.get("pre_context").is_none());
        assert!(frame.get("context_line").is_none());
        assert!(frame.get("post_context").is_none());
    }

    #[test]
    fn sanitise_strips_breadcrumb_data_and_message() {
        let mut event = parse(
            r#"{
                "breadcrumbs": [{
                    "category": "http",
                    "level": "info",
                    "timestamp": "2026-05-11T00:00:00Z",
                    "data": {"url": "/upload?tfn=123456789", "body": "raw PDF"},
                    "message": "user uploaded tax document for Alex Citizen"
                }]
            }"#,
        );
        sanitise_event_value(&mut event);
        let crumb = &event["breadcrumbs"][0];
        assert_eq!(crumb["category"], "http");
        assert_eq!(crumb["message"], "<scrubbed>");
        assert!(crumb["data"].as_object().expect("data").is_empty());
    }

    #[test]
    fn sanitise_strips_secret_keyed_extras() {
        let mut event = parse(
            r#"{
                "extra": {
                    "api_key": "live-secret",
                    "session_id": "keep-me",
                    "Authorization-Bearer": "abc",
                    "request_id": "keep-me-too"
                }
            }"#,
        );
        sanitise_event_value(&mut event);
        let extra = event["extra"].as_object().expect("extra is object");
        assert!(!extra.contains_key("api_key"));
        assert!(!extra.contains_key("Authorization-Bearer"));
        assert_eq!(extra["session_id"], "keep-me");
        assert_eq!(extra["request_id"], "keep-me-too");
    }

    #[test]
    fn sanitise_drops_user_block_entirely() {
        let mut event = parse(
            r#"{
                "user": {"id": "abc", "ip_address": "192.0.2.1"},
                "level": "error"
            }"#,
        );
        sanitise_event_value(&mut event);
        assert!(event.get("user").is_none());
        assert_eq!(event["level"], "error");
    }

    /// The test that anchors ADR-0008: build an event containing a
    /// known PII string in every leaky vector, sanitise, serialise,
    /// assert the PII string is nowhere in the outbound payload.
    #[test]
    fn pii_never_survives_sanitiser_to_outbound_payload() {
        const PII_NAME: &str = "Alex Citizen";
        const PII_TFN: &str = "123 456 789";
        const PII_BODY: &str = "<pdf>raw form with TFN 123 456 789</pdf>";

        // Notes:
        // - `extra` only carries secret-keyed PII (auth_token, api_key)
        //   which the regex strips. Cloak code MUST NOT put PII under
        //   non-secret keys like `applicant_name`; ADR-0008's allow-list
        //   model treats unknown extras as pass-through. The test
        //   asserts the sanitiser, not a hypothetical caller mistake.
        // - The PII body lives in request.data / cookies / vars /
        //   breadcrumbs (all cleared) and the user block (dropped).
        let mut event = parse(&format!(
            r#"{{
                "exception": {{
                    "values": [{{
                        "type": "panic",
                        "value": "synthetic crash",
                        "stacktrace": {{
                            "frames": [{{
                                "filename": "/Users/daniel/cloak-app/desktop/src-tauri/src/lib.rs",
                                "vars": {{"name": "{PII_NAME}", "tfn": "{PII_TFN}"}},
                                "context_line": "let name = \"{PII_NAME}\";"
                            }}]
                        }}
                    }}]
                }},
                "request": {{
                    "url": "http://127.0.0.1:8080/api/canvas/doc_1/{PII_NAME} TaxReturn.pdf",
                    "data": "{PII_BODY}",
                    "cookies": "name={PII_NAME}",
                    "headers": {{"X-User": "{PII_NAME}"}}
                }},
                "breadcrumbs": [{{
                    "category": "http",
                    "data": {{"text": "{PII_NAME} uploaded a doc"}},
                    "message": "Processing TFN {PII_TFN}"
                }}],
                "extra": {{
                    "api_key": "live-secret-{PII_TFN}",
                    "auth_token": "Bearer {PII_NAME}"
                }},
                "user": {{"username": "{PII_NAME}"}}
            }}"#
        ));

        sanitise_event_value(&mut event);
        let serialised = serde_json::to_string(&event).expect("serialises");

        assert!(
            !serialised.contains(PII_NAME),
            "PII name leaked into outbound payload: {serialised}"
        );
        assert!(
            !serialised.contains(PII_TFN),
            "PII TFN leaked into outbound payload: {serialised}"
        );
        assert!(
            !serialised.contains(PII_BODY),
            "PII body leaked into outbound payload: {serialised}"
        );
    }

    #[test]
    fn sanitise_passes_non_object_input_through() {
        let mut event = Value::String("not-an-event".into());
        sanitise_event_value(&mut event);
        assert_eq!(event, Value::String("not-an-event".into()));
    }

    #[test]
    fn sanitise_handles_empty_object() {
        let mut event = Value::Object(Map::new());
        sanitise_event_value(&mut event);
        assert!(event.as_object().expect("object").is_empty());
    }
}
