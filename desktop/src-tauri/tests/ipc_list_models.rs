// Integration tests for `IpcClient::list_models`.
//
// Pattern (will repeat for each of the 17 sidecar routes wired through R1):
//   1. Spin httpmock server on a random port.
//   2. Build IpcClient with `{server.base_url()}/api` and a fixed test token.
//   3. Mock /api/models endpoint with a representative response.
//   4. Call client.list_models() and assert structured success.
//   5. Separately: assert error path (500, malformed body, transport).
//
// Bearer-auth header is asserted in the happy-path mock so we catch
// regressions in `IpcClient::get_json` token wiring.

use cloak_desktop_lib::dto::ipc::IpcClient;
use cloak_desktop_lib::dto::models::ModelsResponse;
use httpmock::prelude::*;

const TEST_TOKEN: &str = "test-token-32-bytes-of-fixed-data";

#[tokio::test]
async fn list_models_returns_typed_response_on_200() {
    let server = MockServer::start_async().await;
    let mock = server
        .mock_async(|when, then| {
            when.method(GET)
                .path("/api/models")
                .header("authorization", format!("Bearer {TEST_TOKEN}"));
            then.status(200)
                .header("content-type", "application/json")
                .body(
                    r#"{"models":[
                        {"id":"pi:glm","label":"GLM","provider":"pi","model":"glm"},
                        {"id":"openai:gpt-4o","label":"GPT-4o","provider":"openai","model":"gpt-4o"}
                    ],"piAvailable":true}"#,
                );
        })
        .await;

    let base_url = format!("{}/api", server.base_url());
    let client = IpcClient::new(base_url, TEST_TOKEN);

    let response: ModelsResponse = client.list_models().await.expect("list_models success");

    mock.assert_async().await;
    assert!(response.pi_available);
    assert_eq!(response.models.len(), 2);
    assert_eq!(response.models[0].id, "pi:glm");
    assert_eq!(response.models[1].provider, "openai");
}

#[tokio::test]
async fn list_models_surfaces_server_error_with_truncated_body() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET).path("/api/models");
            then.status(500).body("server boom");
        })
        .await;

    let client = IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN);
    let error = client
        .list_models()
        .await
        .expect_err("expected error on 500");

    let message = error.to_string();
    assert!(message.contains("500"), "missing status: {message}");
    assert!(
        message.contains("server boom"),
        "missing body excerpt: {message}"
    );
}

#[tokio::test]
async fn list_models_returns_decode_error_for_malformed_body() {
    let server = MockServer::start_async().await;
    let _mock = server
        .mock_async(|when, then| {
            when.method(GET).path("/api/models");
            then.status(200)
                .header("content-type", "application/json")
                .body(r#"{"models": "not-an-array"}"#);
        })
        .await;

    let client = IpcClient::new(format!("{}/api", server.base_url()), TEST_TOKEN);
    let error = client
        .list_models()
        .await
        .expect_err("expected decode error");

    assert!(
        error.to_string().to_lowercase().contains("decode"),
        "expected decode error, got: {error}"
    );
}

#[tokio::test]
async fn list_models_returns_transport_error_when_server_unreachable() {
    // Bind+drop a TCP listener to claim a port, then immediately let the
    // OS reclaim it. Connecting to it within milliseconds yields ECONNREFUSED.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").expect("bind ephemeral port");
    let port = listener.local_addr().expect("local addr").port();
    drop(listener);

    let client = IpcClient::new(format!("http://127.0.0.1:{port}/api"), TEST_TOKEN);
    let error = client
        .list_models()
        .await
        .expect_err("expected transport error against closed port");

    assert!(
        error.to_string().to_lowercase().contains("transport"),
        "expected transport error, got: {error}"
    );
}
