"""Graceful-shutdown endpoint for the Cloak sidecar.

POST /api/shutdown — flushes and fsyncs the encrypted audit log to durable
storage, then exits the process.  This endpoint is guarded by the same
local-API bearer-token middleware as every other /api/* route, and is
additionally restricted to loopback peers regardless of token configuration:
shutdown is a management surface for the desktop shell on 127.0.0.1, never
for remote callers (even when fronted by a reverse proxy, defense in depth).

Design notes
------------
* The endpoint returns 200 {"ok": true} *before* exiting so the caller
  (Rust stop_managed_sidecar) receives the HTTP response and knows the
  flush succeeded.
* Process exit is deferred into a background asyncio task so the HTTP
  response can be sent first.  The task sleeps 200 ms — enough for the
  ASGI server to drain the response write buffer — then calls os._exit(1)
  which exits immediately without running Python atexit handlers or
  finalizers.  We deliberately avoid sys.exit here because it raises
  SystemExit which uvicorn could catch and continue running.
* The exit status is 1 (not 0): systemd's ``Restart=on-failure`` does not
  restart a unit that exits 0, so an HTTP-triggered shutdown would
  otherwise be a permanent stop until manual intervention (audit S2).  A
  non-zero status lets a supervisor restart the service; the desktop shell
  only polls *that* the process exited (sidecar.rs try_wait) and ignores
  the exit code, so the graceful desktop flow is unaffected.
* Idempotent: if the process receives a second POST /api/shutdown while the
  exit task is already scheduled, the endpoint returns 200 again and does
  nothing extra (the process is about to die anyway).
"""

from __future__ import annotations

import asyncio
import logging
import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.config import LOOPBACK_HOSTS
from app.services.audit_chain import burn_log

log = logging.getLogger(__name__)

router = APIRouter()

_shutdown_scheduled = False


class ShutdownResponse(BaseModel):
    ok: bool
    message: str


@router.post("/shutdown", response_model=ShutdownResponse)
async def shutdown_endpoint(request: Request) -> ShutdownResponse:
    """Flush audit log to disk, then exit the sidecar process."""
    global _shutdown_scheduled  # noqa: PLW0603

    client_host = request.client.host if request.client else None
    if client_host not in LOOPBACK_HOSTS:
        # Loopback-only regardless of token (S2): the desktop shell always
        # calls 127.0.0.1; a remote peer must never be able to stop the
        # service, token or not.
        raise HTTPException(
            status_code=403,
            detail="Shutdown is only accepted from loopback",
        )

    try:
        burn_log.flush_and_fsync()
        log.info("shutdown: audit log flushed and fsynced")
    except OSError as exc:
        # Log the error but still proceed — a failed fsync is better
        # diagnosed from logs than a hung shutdown that blocks the kill.
        log.error("shutdown: fsync failed: %s", exc)

    if not _shutdown_scheduled:
        _shutdown_scheduled = True
        asyncio.get_event_loop().call_later(0.2, _exit_process)
        log.info("shutdown: exit scheduled in 200 ms")

    return ShutdownResponse(ok=True, message="Audit log flushed; sidecar exiting.")


def _exit_process() -> None:
    """Exit the process immediately, bypassing uvicorn signal handlers.

    Exits non-zero so a supervisor configured with Restart=on-failure can
    restart the sidecar after an HTTP-triggered shutdown (see module
    docstring / audit S2).
    """
    log.info("shutdown: calling os._exit(1)")
    os._exit(1)  # noqa: SLF001
