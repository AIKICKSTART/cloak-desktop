// Integration tests for /api/ask SSE streaming. The httpmock server
// serves a static SSE-formatted body; our parser reassembles it into
// SseEvent items.

use cloak_desktop_lib::dto::ask::AskRequest;
use cloak_desktop_lib::dto::ipc::{IpcClient, SseEvent};
use futures_util::stream::StreamExt;
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";

fn client_for(server: &MockServer) -> IpcClient {
    IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN)
}

async fn collect_events(
    client: &IpcClient,
    request: &AskRequest,
) -> Vec<SseEvent> {
    let stream = client.ask(request).await.expect("ask stream open");
    futures_util::pin_mut!(stream);
    let mut events: Vec<SseEvent> = Vec::new();
    while let Some(event_result) = stream.next().await {
        events.push(event_result.expect("event ok"));
    }
    events
}

fn ask_request() -> AskRequest {
    AskRequest {
        document_id: "doc-abcdef".to_string(),
        question: "What does this say?".to_string(),
        model: Some("MiniMax-M2.7-highspeed".to_string()),
    }
}

#[tokio::test]
async fn ask_streams_three_events_in_order() {
    let server = MockServer::start_async().await;
    let body = "event: delta\ndata: hello\n\nevent: delta\ndata: world\n\nevent: done\ndata: {}\n\n";
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST)
                .path("/api/ask")
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "text/event-stream")
                .body(body);
        })
        .await;

    let client = client_for(&server);
    let events = collect_events(&client, &ask_request()).await;

    assert_eq!(events.len(), 3, "expected 3 events, got {events:?}");
    assert_eq!(events[0].event.as_deref(), Some("delta"));
    assert_eq!(events[0].data, "hello");
    assert_eq!(events[1].data, "world");
    assert_eq!(events[2].event.as_deref(), Some("done"));
    assert_eq!(events[2].data, "{}");
}

#[tokio::test]
async fn ask_handles_multiline_data_field() {
    let server = MockServer::start_async().await;
    // `data:` repeated on multiple lines should be joined with `\n`
    let body = "event: tool_use_start\ndata: line one\ndata: line two\n\n";
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/ask");
            then.status(200)
                .header("content-type", "text/event-stream")
                .body(body);
        })
        .await;

    let client = client_for(&server);
    let events = collect_events(&client, &ask_request()).await;

    assert_eq!(events.len(), 1);
    assert_eq!(events[0].event.as_deref(), Some("tool_use_start"));
    assert_eq!(events[0].data, "line one\nline two");
}

#[tokio::test]
async fn ask_skips_comments_and_unsupported_fields() {
    let server = MockServer::start_async().await;
    let body = ": heartbeat\n\nid: 42\nretry: 1000\nevent: ping\ndata: pong\n\n";
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/ask");
            then.status(200)
                .header("content-type", "text/event-stream")
                .body(body);
        })
        .await;

    let client = client_for(&server);
    let events = collect_events(&client, &ask_request()).await;

    // Comment line alone produces no event; the second block does.
    assert_eq!(events.len(), 1);
    assert_eq!(events[0].event.as_deref(), Some("ping"));
    assert_eq!(events[0].data, "pong");
}

#[tokio::test]
async fn ask_surfaces_non_200_before_streaming() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(POST).path("/api/ask");
            then.status(503).body("upstream model unavailable");
        })
        .await;

    let client = client_for(&server);
    let error = client
        .ask(&ask_request())
        .await
        .err()
        .expect("expected pre-stream error");

    let message = error.to_string();
    assert!(message.contains("503"), "got: {message}");
}
