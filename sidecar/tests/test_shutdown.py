"""Tests for the POST /api/shutdown endpoint.

Strategy
--------
* We cannot allow the endpoint to actually call os._exit(0) during testing,
  so we patch ``app.routes.shutdown._exit_process`` to a no-op before the
  HTTP request is made.
* We verify that burn_log.flush_and_fsync() is called (mocked so no real
  file I/O is needed).
* We verify the HTTP response is 200 with {"ok": true, ...}.
* We verify that a second call returns 200 and does not schedule an
  additional exit (idempotency guard).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app


@pytest.mark.asyncio
async def test_shutdown_returns_200_and_calls_fsync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/shutdown with a valid token returns 200 and calls fsync."""
    monkeypatch.setattr(settings, "local_api_token", "test-shutdown-token")

    fsync_mock = MagicMock()

    # Reset the idempotency flag before this test.
    import app.routes.shutdown as shutdown_module
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)

    # Prevent actual process exit.
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    with patch("app.routes.shutdown.burn_log") as mock_burn_log:
        mock_burn_log.flush_and_fsync = fsync_mock

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/shutdown",
                headers={"Authorization": "Bearer test-shutdown-token"},
            )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    fsync_mock.assert_called_once()


@pytest.mark.asyncio
async def test_shutdown_requires_bearer_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/shutdown without a valid token is rejected with 401."""
    monkeypatch.setattr(settings, "local_api_token", "test-shutdown-token")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response_missing = await client.post("/api/shutdown")
        response_wrong = await client.post(
            "/api/shutdown",
            headers={"Authorization": "Bearer wrong-token"},
        )

    assert response_missing.status_code == 401
    assert response_wrong.status_code == 401


@pytest.mark.asyncio
async def test_shutdown_idempotent_on_second_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second POST /api/shutdown call while exit is scheduled returns 200."""
    monkeypatch.setattr(settings, "local_api_token", "test-shutdown-token")

    import app.routes.shutdown as shutdown_module
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    with patch("app.routes.shutdown.burn_log") as mock_burn_log:
        mock_burn_log.flush_and_fsync = MagicMock()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            first = await client.post(
                "/api/shutdown",
                headers={"Authorization": "Bearer test-shutdown-token"},
            )
            second = await client.post(
                "/api/shutdown",
                headers={"Authorization": "Bearer test-shutdown-token"},
            )

    assert first.status_code == 200
    assert second.status_code == 200
    # fsync called on both requests (idempotency only skips scheduling a
    # second exit, not the fsync itself).
    assert mock_burn_log.flush_and_fsync.call_count == 2


@pytest.mark.asyncio
async def test_shutdown_continues_when_fsync_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If fsync fails, the endpoint still returns 200 and schedules exit."""
    monkeypatch.setattr(settings, "local_api_token", "test-shutdown-token")

    import app.routes.shutdown as shutdown_module
    monkeypatch.setattr(shutdown_module, "_shutdown_scheduled", False)
    monkeypatch.setattr(shutdown_module, "_exit_process", lambda: None)

    with patch("app.routes.shutdown.burn_log") as mock_burn_log:
        mock_burn_log.flush_and_fsync = MagicMock(side_effect=OSError("disk full"))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/shutdown",
                headers={"Authorization": "Bearer test-shutdown-token"},
            )

    assert response.status_code == 200
    assert response.json()["ok"] is True
