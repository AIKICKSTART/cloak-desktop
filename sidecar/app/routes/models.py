"""Expose the curated chat-model dropdown to the frontend.

The list lives in ``services.pi_chat.AVAILABLE_MODELS`` — single source of
truth. Each entry has a stable ``id`` (``provider:model``) that the
frontend sends back through ``/api/ask``.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from pydantic import BaseModel

from app.services.cli_chat import AVAILABLE_CLI_MODELS, CliModel, cli_available
from app.services.pi_chat import AVAILABLE_MODELS, pi_available

router = APIRouter()

# CLI availability probes spawn `codex`/`claude` subprocesses (up to ~12s
# each, S5). They run in a worker thread — one probe per provider — with an
# overall deadline so a hung CLI can never stall the event loop; on timeout
# the CLI entries are simply omitted for this request.
_CLI_PROBE_TIMEOUT_SECONDS = 10.0


class ModelInfo(BaseModel):
    id: str
    label: str
    provider: str
    model: str


class ModelsResponse(BaseModel):
    models: list[ModelInfo]
    piAvailable: bool


def _probe_cli_models() -> list[CliModel]:
    """Probe each CLI provider once, then filter the catalog (blocking)."""
    providers = {m.provider for m in AVAILABLE_CLI_MODELS}
    available = {provider: cli_available(provider) for provider in providers}
    return [m for m in AVAILABLE_CLI_MODELS if available[m.provider]]


@router.get("/models", response_model=ModelsResponse)
async def list_models() -> ModelsResponse:
    try:
        probed = await asyncio.wait_for(
            asyncio.to_thread(_probe_cli_models),
            timeout=_CLI_PROBE_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        probed = []
    pi_models = [
        ModelInfo(id=m.id, label=m.label, provider=m.provider, model=m.model)
        for m in AVAILABLE_MODELS
    ]
    cli_models = [
        ModelInfo(id=m.id, label=m.label, provider=m.provider, model=m.model or m.id)
        for m in probed
    ]
    # pi models stay first: the desktop workspace defaults to models[0] as
    # its chat backend (S25), so CLI models are appended as opt-in entries
    # rather than silently becoming the default.
    return ModelsResponse(
        models=[*pi_models, *cli_models],
        piAvailable=pi_available(),
    )
