from __future__ import annotations

import asyncio
import logging
import time
from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

import app.main as main_module
import app.routes.models as models_route
import app.routes.shutdown as shutdown_module
from app.config import settings
from app.main import app
from app.services.cli_chat import AVAILABLE_CLI_MODELS
from app.services.pi_chat import AVAILABLE_MODELS
from app.session import store

_PDF_BYTES = b"%PDF-1.4 cloak auth-test"


@pytest.mark.asyncio
async def test_protected_api_route_rejects_invalid_bearer_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", "launch-token")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.get("/api/models")
        invalid = await client.get(
            "/api/models",
            headers={"Authorization": "Bearer wrong-token"},
        )
        valid = await client.get(
            "/api/models",
            headers={"Authorization": "Bearer launch-token"},
        )

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert valid.status_code == 200


@pytest.mark.asyncio
async def test_health_routes_remain_public_when_local_api_token_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", "launch-token")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        root_health = await client.get("/health")
        api_health = await client.get("/api/health")

    assert root_health.status_code == 200
    assert root_health.json()["status"] == "ok"
    assert api_health.status_code == 200
    assert api_health.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_health_route_allows_native_tauri_origin() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/health",
            headers={"Origin": "http://tauri.localhost"},
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://tauri.localhost"


@pytest.mark.asyncio
async def test_health_route_allows_desktop_vite_preview_origin() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:4174"},
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:4174"


# ---------------------------------------------------------------------------
# S1 — fail-closed auth when CLOAK_LOCAL_API_TOKEN is unset
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_api_fails_closed_when_token_unset_on_non_loopback_bind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "0.0.0.0")
    monkeypatch.setattr(settings, "allow_unauthenticated", False)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        api = await client.get("/api/models")
        health = await client.get("/api/health")

    assert api.status_code == 503
    assert "CLOAK_LOCAL_API_TOKEN" in api.json()["detail"]
    assert health.status_code == 200


@pytest.mark.asyncio
async def test_allow_unauthenticated_flag_serves_api_on_non_loopback_bind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "0.0.0.0")
    monkeypatch.setattr(settings, "allow_unauthenticated", True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/models")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_token_unset_on_loopback_bind_still_serves_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "127.0.0.1")
    monkeypatch.setattr(settings, "allow_unauthenticated", False)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/models")

    assert response.status_code == 200


def test_startup_warning_emitted_when_token_unset_on_loopback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "127.0.0.1")

    with caplog.at_level(logging.WARNING, logger="app.main"):
        main_module._warn_if_unauthenticated()

    assert "WITHOUT authentication" in caplog.text


def test_startup_error_emitted_when_token_unset_on_non_loopback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "0.0.0.0")
    monkeypatch.setattr(settings, "allow_unauthenticated", False)

    with caplog.at_level(logging.ERROR, logger="app.main"):
        main_module._warn_if_unauthenticated()

    assert "refused with 503" in caplog.text


def test_no_startup_warning_when_token_configured(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", "launch-token")

    with caplog.at_level(logging.WARNING, logger="app.main"):
        main_module._warn_if_unauthenticated()

    assert caplog.text == ""


# ---------------------------------------------------------------------------
# S2 — /api/shutdown is loopback-only regardless of token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_shutdown_rejects_non_loopback_client_even_with_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", "launch-token")
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    transport = ASGITransport(app=app, client=("203.0.113.9", 51515))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/shutdown",
            headers={"Authorization": "Bearer launch-token"},
        )

    assert response.status_code == 403
    assert shutdown_module._shutdown_scheduled is False


@pytest.mark.asyncio
async def test_shutdown_rejects_non_loopback_client_when_token_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "127.0.0.1")
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    transport = ASGITransport(app=app, client=("198.51.100.7", 40000))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/shutdown")

    assert response.status_code == 403
    assert shutdown_module._shutdown_scheduled is False


@pytest.mark.asyncio
async def test_shutdown_allowed_from_loopback_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "sidecar_host", "127.0.0.1")
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    with patch("app.routes.shutdown.burn_log") as mock_burn_log:
        mock_burn_log.flush_and_fsync = MagicMock()

        transport = ASGITransport(app=app)  # default client is 127.0.0.1
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/shutdown")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert shutdown_module._shutdown_scheduled is True


# ---------------------------------------------------------------------------
# S4 / S24 — upload chat gate: Origin alone is spoofable
# ---------------------------------------------------------------------------


async def _upload_chat_allowed(client: AsyncClient, origin: str) -> bool:
    response = await client.post(
        "/api/upload",
        files={"file": ("doc.pdf", _PDF_BYTES, "application/pdf")},
        headers={"Origin": origin},
    )
    assert response.status_code == 200
    session = store.get(response.json()["documentId"])
    assert session is not None
    return session.chat_allowed


@pytest.mark.asyncio
async def test_upload_spoofed_origin_from_non_loopback_client_denies_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", None)

    transport = ASGITransport(app=app, client=("203.0.113.9", 12345))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        chat_allowed = await _upload_chat_allowed(client, "http://localhost:4174")

    assert chat_allowed is False


@pytest.mark.asyncio
async def test_upload_tauri_origin_on_loopback_allows_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S24 — the packaged WebView2 origin must pass the gate like the vite ones."""
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", None)

    transport = ASGITransport(app=app)  # default client is 127.0.0.1
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        chat_allowed = await _upload_chat_allowed(client, "http://tauri.localhost")

    assert chat_allowed is True


@pytest.mark.asyncio
async def test_upload_origin_fallback_disabled_in_hosted_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Behind the hosted reverse proxy every peer is loopback; the demo token
    is the only chat unlock there, so the origin fallback must stay dead."""
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-secret")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        chat_allowed = await _upload_chat_allowed(client, "http://localhost:4174")

    assert chat_allowed is False


# ---------------------------------------------------------------------------
# S30 — /api/reveal never serves the de-anonymisation map to untrusted callers
# ---------------------------------------------------------------------------


async def _upload_document_id(client: AsyncClient, **kwargs: object) -> str:
    response = await client.post(
        "/api/upload",
        files={"file": ("doc.pdf", _PDF_BYTES, "application/pdf")},
        **kwargs,  # type: ignore[arg-type]
    )
    assert response.status_code == 200
    return response.json()["documentId"]


@pytest.mark.asyncio
async def test_reveal_denied_for_untrusted_session_in_hosted_demo_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-secret")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _upload_document_id(client)
        response = await client.get(f"/api/reveal/{document_id}")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_reveal_allowed_for_trusted_demo_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", "demo-secret")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _upload_document_id(
            client,
            data={"demo_slug": "hr-onboarding"},
            headers={"X-Cloak-Demo-Token": "demo-secret"},
        )
        response = await client.get(f"/api/reveal/{document_id}")

    assert response.status_code == 200
    assert response.json()["documentId"] == document_id


@pytest.mark.asyncio
async def test_reveal_allowed_on_tokenless_loopback_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(settings, "trusted_demo_token", None)

    transport = ASGITransport(app=app)  # default client is 127.0.0.1
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        document_id = await _upload_document_id(client)
        response = await client.get(f"/api/reveal/{document_id}")

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# S28 — oversized Content-Length rejected before the body is read
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_upload_rejects_oversized_content_length_before_reading_body() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/upload",
            content=b"tiny-body",
            headers={
                "Content-Length": str(30 * 1024 * 1024),
                "Content-Type": "multipart/form-data; boundary=x",
            },
        )

    assert response.status_code == 413
    assert response.json()["detail"]["error"]["code"] == "UPLOAD_FAILED"


# ---------------------------------------------------------------------------
# S5 / S25 — /api/models: ordering and event-loop friendliness
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_models_lists_pi_models_before_cli_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S25 — the desktop defaults to models[0]; CLI entries are opt-in."""
    monkeypatch.setattr(settings, "local_api_token", None)
    monkeypatch.setattr(models_route, "cli_available", lambda provider: True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/models")

    assert response.status_code == 200
    ids = [m["id"] for m in response.json()["models"]]
    pi_ids = [m.id for m in AVAILABLE_MODELS]
    cli_ids = [m.id for m in AVAILABLE_CLI_MODELS]
    assert ids[: len(pi_ids)] == pi_ids
    assert ids[len(pi_ids) :] == cli_ids


@pytest.mark.asyncio
async def test_models_cli_probe_does_not_block_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)

    def slow_probe(provider: str) -> bool:
        time.sleep(0.4)
        return True

    monkeypatch.setattr(models_route, "cli_available", slow_probe)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        models_task = asyncio.create_task(client.get("/api/models"))
        await asyncio.sleep(0.05)  # let the probe thread start
        start = time.monotonic()
        health = await client.get("/api/health")
        health_elapsed = time.monotonic() - start
        models_response = await models_task

    assert health.status_code == 200
    assert health_elapsed < 0.3  # served while the probes slept in a thread
    assert models_response.status_code == 200


@pytest.mark.asyncio
async def test_models_returns_pi_models_when_cli_probe_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "local_api_token", None)

    def hung_probe(provider: str) -> bool:
        time.sleep(0.5)
        return True

    monkeypatch.setattr(models_route, "cli_available", hung_probe)
    monkeypatch.setattr(models_route, "_CLI_PROBE_TIMEOUT_SECONDS", 0.05)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/models")

    assert response.status_code == 200
    ids = [m["id"] for m in response.json()["models"]]
    assert ids == [m.id for m in AVAILABLE_MODELS]
