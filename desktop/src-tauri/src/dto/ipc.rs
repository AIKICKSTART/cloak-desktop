use async_stream::try_stream;
use bytes::Bytes;
use futures_util::stream::{Stream, StreamExt};
use serde::de::DeserializeOwned;
use serde::Serialize;
use thiserror::Error;

/// Errors surfaced by the IPC client when talking to the local sidecar.
///
/// All variants are safe to log or send to Sentry through the
/// telemetry sanitiser (ADR-0008): no request bodies, no header values,
/// no PII. Server-error bodies are truncated by the caller before
/// forwarding upstream.
#[derive(Debug, Error)]
pub enum IpcError {
    #[error("sidecar not ready: {0}")]
    NotReady(String),
    #[error("transport: {0}")]
    Transport(String),
    #[error("server error {status}: {body}")]
    Server { status: u16, body: String },
    #[error("decode: {0}")]
    Decode(String),
}

/// Thin reqwest-based client for the local sidecar API.
///
/// `base_url` MUST be of the form `http://127.0.0.1:{port}/api`. The
/// constructor does not validate this — the caller (typically a Tauri
/// command building from `compose_base_url`) is responsible for that
/// invariant.
pub struct IpcClient {
    base_url: String,
    token: String,
    inner: reqwest::Client,
}

impl IpcClient {
    pub fn new(base_url: impl Into<String>, token: impl Into<String>) -> Self {
        Self {
            base_url: base_url.into(),
            token: token.into(),
            inner: reqwest::Client::new(),
        }
    }

    /// Issue a GET against `{base_url}{path}` and decode the JSON body
    /// into `T`. Bearer-auth is set automatically.
    pub async fn get_json<T: DeserializeOwned>(&self, path: &str) -> Result<T, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let response = self
            .inner
            .get(&url)
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        decode_json(response).await
    }

    /// Issue a POST with JSON body `B` against `{base_url}{path}` and
    /// decode the JSON response into `T`. Bearer-auth is set
    /// automatically.
    pub async fn post_json<B: Serialize, T: DeserializeOwned>(
        &self,
        path: &str,
        body: &B,
    ) -> Result<T, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let response = self
            .inner
            .post(&url)
            .bearer_auth(&self.token)
            .json(body)
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        decode_json(response).await
    }

    /// POST without a request body. Used by FastAPI routes that take
    /// only path params (e.g. `/api/studio/{documentId}/{action}`).
    /// Sends `Content-Length: 0`.
    pub async fn post_no_body<T: DeserializeOwned>(&self, path: &str) -> Result<T, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let response = self
            .inner
            .post(&url)
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        decode_json(response).await
    }

    /// POST a multipart/form-data request. Used by `/api/upload` and
    /// `/api/preview` — the only endpoints that take file uploads.
    ///
    /// `extra_form_fields` and `extra_headers` are passed through as
    /// additional Form parts and HTTP headers respectively. Bearer-auth
    /// is added automatically; do not duplicate it in `extra_headers`.
    pub async fn post_multipart<T: DeserializeOwned>(
        &self,
        path: &str,
        upload: MultipartUpload,
    ) -> Result<T, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let part = reqwest::multipart::Part::bytes(upload.bytes)
            .file_name(upload.filename)
            .mime_str(&upload.mime)
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        let mut form = reqwest::multipart::Form::new().part(upload.file_field, part);
        for (name, value) in upload.form_fields {
            form = form.text(name, value);
        }
        let mut request = self.inner.post(&url).bearer_auth(&self.token).multipart(form);
        for (name, value) in upload.extra_headers {
            request = request.header(name, value);
        }
        let response = request
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        decode_json(response).await
    }

    /// POST a JSON body and stream `text/event-stream` responses back as
    /// `SseEvent` items. Used by `/api/ask`. The stream terminates when
    /// the upstream connection closes or an unparseable chunk arrives.
    ///
    /// Per ask.py:48, the sidecar always returns 200 even for in-band
    /// errors — the SSE event payloads carry the error type. This helper
    /// reflects that: a 200 status starts streaming; non-200 surfaces as
    /// `IpcError::Server` before the stream begins.
    pub async fn post_json_sse<B: Serialize>(
        &self,
        path: &str,
        body: &B,
    ) -> Result<impl Stream<Item = Result<SseEvent, IpcError>>, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let response = self
            .inner
            .post(&url)
            .bearer_auth(&self.token)
            .json(body)
            .header("accept", "text/event-stream")
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        let status = response.status();
        if !status.is_success() {
            let body_text = response.text().await.unwrap_or_default();
            return Err(IpcError::Server {
                status: status.as_u16(),
                body: truncate_body(&body_text),
            });
        }
        Ok(parse_sse(response.bytes_stream()))
    }

    /// GET raw bytes plus content-type. Used by binary endpoints
    /// (`/api/pdf/{id}`, `/api/canvas/{id}/{filename}`,
    /// `/api/pdf-variant/{id}/{variant}`).
    pub async fn get_bytes(&self, path: &str) -> Result<BinaryArtifact, IpcError> {
        let url = format!("{}{}", self.base_url, path);
        let response = self
            .inner
            .get(&url)
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        let status = response.status();
        if !status.is_success() {
            let body = response.text().await.unwrap_or_default();
            return Err(IpcError::Server {
                status: status.as_u16(),
                body: truncate_body(&body),
            });
        }
        let mime = response
            .headers()
            .get(reqwest::header::CONTENT_TYPE)
            .and_then(|value| value.to_str().ok())
            .unwrap_or("application/octet-stream")
            .to_string();
        let bytes = response
            .bytes()
            .await
            .map_err(|error| IpcError::Transport(error.to_string()))?;
        Ok(BinaryArtifact {
            bytes: bytes.to_vec(),
            mime,
        })
    }
}

/// Multipart upload request shape. Used as the input to
/// `IpcClient::post_multipart`. `file_field` matches the FastAPI
/// `File(...)` parameter name (e.g. `"file"`).
pub struct MultipartUpload {
    pub file_field: String,
    pub bytes: Vec<u8>,
    pub filename: String,
    pub mime: String,
    /// Additional `Form(...)` fields (e.g. `("demo_slug", "abc")`).
    pub form_fields: Vec<(String, String)>,
    /// Additional HTTP headers (e.g. `("X-Cloak-Demo-Token", "...")`).
    pub extra_headers: Vec<(String, String)>,
}

/// Single Server-Sent Event from `/api/ask`.
///
/// `event` is the optional `event:` field; `data` is the `data:` field
/// (typically JSON). Multi-line `data:` is concatenated with `\n`.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize, PartialEq, Eq)]
pub struct SseEvent {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub event: Option<String>,
    pub data: String,
}

/// Raw bytes returned by binary endpoints, plus the upstream
/// `Content-Type`. The Tauri command layer hands this to the frontend
/// which converts to a Blob / data URL as needed.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct BinaryArtifact {
    pub bytes: Vec<u8>,
    pub mime: String,
}

/// Shared response decoder. Any non-2xx becomes `IpcError::Server` with
/// a truncated body excerpt; a JSON parse failure becomes
/// `IpcError::Decode`.
async fn decode_json<T: DeserializeOwned>(response: reqwest::Response) -> Result<T, IpcError> {
    let status = response.status();
    if !status.is_success() {
        let body = response.text().await.unwrap_or_default();
        return Err(IpcError::Server {
            status: status.as_u16(),
            body: truncate_body(&body),
        });
    }
    response
        .json::<T>()
        .await
        .map_err(|error| IpcError::Decode(error.to_string()))
}

/// Server-error bodies are kept short to avoid leaking long payloads
/// into logs or Sentry. The first 256 chars are enough to identify
/// most error envelopes.
fn truncate_body(body: &str) -> String {
    const MAX: usize = 256;
    if body.len() <= MAX {
        body.to_string()
    } else {
        format!("{}…", &body[..MAX])
    }
}

/// Minimal SSE parser. Splits the byte stream on `\n\n` boundaries and
/// extracts `event:` and `data:` fields. Per the W3C spec, multi-line
/// `data:` values are joined with a literal `\n`.
///
/// Comment lines (`:` prefix) and other field types (`id:`, `retry:`)
/// are ignored — `/api/ask` does not use them.
fn parse_sse<S>(byte_stream: S) -> impl Stream<Item = Result<SseEvent, IpcError>>
where
    S: Stream<Item = Result<Bytes, reqwest::Error>>,
{
    try_stream! {
        let mut byte_stream = Box::pin(byte_stream);
        let mut buffer = String::new();
        while let Some(chunk_result) = byte_stream.next().await {
            let chunk = chunk_result
                .map_err(|error| IpcError::Transport(error.to_string()))?;
            buffer.push_str(&String::from_utf8_lossy(&chunk));
            while let Some(boundary) = find_event_boundary(&buffer) {
                let raw_event = buffer[..boundary.event_end].to_string();
                buffer.drain(..boundary.next_start);
                if let Some(event) = parse_event_block(&raw_event) {
                    yield event;
                }
            }
        }
        // Flush trailing block (server closed without a final blank line)
        if !buffer.trim().is_empty() {
            if let Some(event) = parse_event_block(&buffer) {
                yield event;
            }
        }
    }
}

struct EventBoundary {
    event_end: usize,
    next_start: usize,
}

/// Find the first `\n\n` (LF LF) or `\r\n\r\n` (CRLF CRLF) separator.
/// Returns the byte index where the event ends and where the next
/// event starts. Returns None if no full event is present yet.
fn find_event_boundary(buffer: &str) -> Option<EventBoundary> {
    if let Some(idx) = buffer.find("\r\n\r\n") {
        return Some(EventBoundary {
            event_end: idx,
            next_start: idx + 4,
        });
    }
    if let Some(idx) = buffer.find("\n\n") {
        return Some(EventBoundary {
            event_end: idx,
            next_start: idx + 2,
        });
    }
    None
}

fn parse_event_block(block: &str) -> Option<SseEvent> {
    let mut event_name: Option<String> = None;
    let mut data_lines: Vec<&str> = Vec::new();
    for raw_line in block.split('\n') {
        let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
        if line.is_empty() || line.starts_with(':') {
            continue;
        }
        if let Some(value) = line.strip_prefix("event:") {
            event_name = Some(value.trim_start().to_string());
        } else if let Some(value) = line.strip_prefix("data:") {
            data_lines.push(value.strip_prefix(' ').unwrap_or(value));
        }
        // ignore id:, retry:, and other unsupported fields
    }
    if data_lines.is_empty() && event_name.is_none() {
        return None;
    }
    Some(SseEvent {
        event: event_name,
        data: data_lines.join("\n"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn truncate_body_keeps_short_bodies_intact() {
        let short = "boom";
        assert_eq!(truncate_body(short), "boom");
    }

    #[test]
    fn truncate_body_clamps_long_bodies() {
        let long = "a".repeat(500);
        let truncated = truncate_body(&long);
        assert_eq!(truncated.chars().count(), 257);
        assert!(truncated.ends_with('…'));
    }

    #[test]
    fn parses_data_only_event() {
        let block = "data: hello world";
        let event = parse_event_block(block).expect("parsed event");
        assert!(event.event.is_none());
        assert_eq!(event.data, "hello world");
    }

    #[test]
    fn parses_named_event_with_data() {
        let block = "event: delta\ndata: chunk-1";
        let event = parse_event_block(block).expect("parsed event");
        assert_eq!(event.event.as_deref(), Some("delta"));
        assert_eq!(event.data, "chunk-1");
    }

    #[test]
    fn joins_multiline_data_with_lf() {
        let block = "event: tool_use_start\ndata: line one\ndata: line two";
        let event = parse_event_block(block).expect("parsed event");
        assert_eq!(event.event.as_deref(), Some("tool_use_start"));
        assert_eq!(event.data, "line one\nline two");
    }

    #[test]
    fn ignores_comment_and_unsupported_fields() {
        let block = ":heartbeat\nid: 42\nretry: 1000\nevent: ping\ndata: pong";
        let event = parse_event_block(block).expect("parsed event");
        assert_eq!(event.event.as_deref(), Some("ping"));
        assert_eq!(event.data, "pong");
    }

    #[test]
    fn returns_none_for_empty_block() {
        assert!(parse_event_block("").is_none());
        assert!(parse_event_block(":only-a-comment").is_none());
    }

    #[test]
    fn finds_lf_boundary() {
        let buffer = "data: hello\n\ndata: world";
        let boundary = find_event_boundary(buffer).expect("boundary present");
        assert_eq!(&buffer[..boundary.event_end], "data: hello");
        assert_eq!(&buffer[boundary.next_start..], "data: world");
    }

    #[test]
    fn finds_crlf_boundary() {
        let buffer = "data: hello\r\n\r\ndata: world";
        let boundary = find_event_boundary(buffer).expect("boundary present");
        assert_eq!(&buffer[..boundary.event_end], "data: hello");
        assert_eq!(&buffer[boundary.next_start..], "data: world");
    }
}
