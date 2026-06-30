"""pi chat via the pi-openai-proxy HTTP gateway.

Earlier versions spawned ``node <pi>/dist/cli.js --print --mode json`` per
request. That path was brittle on Windows (shell-script wrapper couldn't
be launched by ``CreateProcess``, silent empty streams, 3-5s node
cold-start). We now talk to ``@victor-software-house/pi-openai-proxy``
over standard OpenAI-compatible HTTP on ``localhost:4141/v1`` — one
long-lived subprocess owned by the user, not the sidecar.

Launch order (dev):
    npm i -g @victor-software-house/pi-openai-proxy
    pi-openai-proxy             # defaults 127.0.0.1:4141

Trust boundary: the user prompt is built from ``session.synthesized_text``
before it ever reaches this module. The proxy only sees synthetic values.
"""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass
from typing import Any

from app.config import pi_proxy_auth_token, settings
from app.services.llm_client import (
    PiProxyChatClient,
    StreamEvent,
    enforce_trust_boundary_messages,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PiModel:
    """One chat model entry exposed via the model dropdown.

    ``id`` doubles as the OpenAI ``model`` field sent to the proxy. The
    proxy accepts the canonical ``provider/model-id`` form always, so we
    use that format here.
    """

    id: str  # dropdown value AND OpenAI model field
    label: str  # short display name
    provider: str
    model: str


# Curated dropdown — the shortlist exposed to the user. These must all
# exist in pi's models.json (which the proxy re-exposes verbatim).
# IDs are the proxy's canonical names (collision-prefixed mode). Verified
# against ``GET http://localhost:4141/v1/models`` — an unprefixed id wins
# when unique across providers; otherwise the ``provider/model`` form is
# required. Keep this list in sync with the proxy's response.
#
# OpenRouter-routed entries were intentionally removed: the production
# self-hosted deployment does not have an OpenRouter subscription. The
# user-facing chat is served exclusively by direct-provider pi proxies
# (MiniMax, Kimi).
AVAILABLE_MODELS: list[PiModel] = [
    PiModel(
        id="openai-codex/gpt-5.4",
        label="Codex Subscription (GPT-5.4)",
        provider="openai-codex",
        model="gpt-5.4",
    ),
    PiModel(
        id="MiniMax-M2.7-highspeed",
        label="MiniMax M2.7 (highspeed)",
        provider="minimax",
        model="MiniMax-M2.7-highspeed",
    ),
]


def list_models() -> list[PiModel]:
    return list(AVAILABLE_MODELS)


def find_model(model_id: str) -> PiModel | None:
    for m in AVAILABLE_MODELS:
        if m.id == model_id:
            return m
    return None


# Cached health probe result. Populated on first call; tests poison this
# dict in conftest to avoid hitting the network.
_PI_PROBE_CACHE: dict[str, bool] = {}


def pi_available() -> bool:
    """True iff the pi-openai-proxy is reachable at ``settings.pi_proxy_url``.

    Caches positive results only. A negative probe re-checks on the next
    call: if the sidecar started before the proxy (common in dev when the
    proxy is launched in a separate terminal), we don't want to cache
    "unavailable" for the sidecar's entire process lifetime. The probe is
    a 500ms TCP hit so re-checking is cheap.
    """
    url = settings.pi_proxy_url
    if _PI_PROBE_CACHE.get(url) is True:
        return True
    ok = _probe_proxy(url)
    if ok:
        _PI_PROBE_CACHE[url] = True
    return ok


def _probe_proxy(base_url: str) -> bool:
    """Best-effort ``GET {base_url}/models`` — 500ms timeout, no body parse."""
    probe_url = base_url.rstrip("/") + "/models"
    req = urllib.request.Request(probe_url, method="GET")  # noqa: S310
    auth_token = pi_proxy_auth_token()
    if auth_token:
        req.add_header("Authorization", f"Bearer {auth_token}")
    try:
        with urllib.request.urlopen(req, timeout=0.5) as resp:  # noqa: S310
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.info("pi proxy probe failed for %s: %s", probe_url, exc)
        return False


class PiChatClient:
    """Thin façade over :class:`PiProxyChatClient` that knows about
    :class:`PiModel` — translates the dropdown ``model_id`` into the
    proxy's canonical model name before streaming.
    """

    def __init__(self) -> None:
        self._inner = PiProxyChatClient()

    async def stream(
        self,
        user_prompt: str,
        *,
        model_id: str,
        forbidden_values: Collection[str] | None = None,
        system_prompt: str | None = None,
    ) -> AsyncIterator[str]:
        model = find_model(model_id)
        if model is None:
            raise ValueError(f"unknown model_id: {model_id}")
        logger.info(
            "pi_chat: proxy request provider=%s model=%s prompt_chars=%d",
            model.provider,
            model.model,
            len(user_prompt),
        )
        async for token in self._inner.stream(
            user_prompt,
            model=model.id,
            forbidden_values=forbidden_values,
            system_prompt=system_prompt,
        ):
            yield token

    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model_id: str,
        tools: list[dict[str, Any]],
        forbidden_values: Collection[str] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        model = find_model(model_id)
        if model is None:
            raise ValueError(f"unknown model_id: {model_id}")
        # Trust boundary: the shared OpenAI tool-stream helper does not gate,
        # so re-scan the outbound messages here before they hit the proxy.
        enforce_trust_boundary_messages(messages, forbidden_values=forbidden_values)
        async for ev in self._inner.stream_with_tools(
            messages,
            model=model.id,
            tools=tools,
        ):
            yield ev
