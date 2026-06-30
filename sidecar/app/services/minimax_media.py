"""MiniMax multimodal generation — image / music / video.

Uses the MiniMax HTTP API endpoints directly (not via pi) and writes the
produced bytes into the session's Canvas scratchpad so the Canvas tab
renders them alongside agent-produced artifacts.

API key source (priority order):
  * ``MINIMAX_API_KEY`` env var
  * ``minimax.apiKey`` in ``~/.pi/agent/models.json``

All three endpoints expect the key as a Bearer token.

Trust boundary: prompts are constructed from the session's SYNTHETIC
text (never raw). As defence-in-depth every ``generate_*`` entry point
re-scans the outbound prompt against the session's authoritative
forbidden originals (same gate as the /ask path) BEFORE any remote
send and fails closed with :class:`TrustBoundaryViolation`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.services import canvas_store
from app.services.llm_client import _enforce_trust_boundary
from app.session import store

logger = logging.getLogger(__name__)

_IMAGE_URL = "https://api.minimax.io/v1/image_generation"
_VIDEO_CREATE_URL = "https://api.minimax.io/v1/video_generation"
_VIDEO_QUERY_URL = "https://api.minimax.io/v1/query/video_generation"
_VIDEO_FILE_URL = "https://api.minimax.io/v1/files/retrieve"
_MUSIC_URL = "https://api.minimax.io/v1/music_generation"


@dataclass(frozen=True)
class GenerateResult:
    ok: bool
    filename: str | None = None
    mime_type: str | None = None
    error: str | None = None


def _enforce_outbound_boundary(document_id: str, prompt: str) -> None:
    """Fail closed before any remote MiniMax send (S12).

    Mirrors the /ask egress gate: literal-scan the prompt against the
    session's raw swap originals (the authoritative forbidden list).
    With no swapped originals the scan falls back to the Presidio
    heuristic inside ``_enforce_trust_boundary``. Raises
    :class:`app.services.llm_client.TrustBoundaryViolation` on a leak.
    """
    session = store.get(document_id)
    forbidden = (
        [r.original for r in session.replacements if r.original and r.policy == "swap"]
        if session is not None
        else []
    )
    _enforce_trust_boundary(prompt, forbidden_values=forbidden, session_id=document_id)


def _api_key() -> str | None:
    env = os.environ.get("MINIMAX_API_KEY")
    if env:
        return env
    try:
        models_json = Path.home() / ".pi" / "agent" / "models.json"
        data = json.loads(models_json.read_text(encoding="utf-8"))
        minimax = data.get("providers", {}).get("minimax", {})
        key = minimax.get("apiKey")
        return key if isinstance(key, str) and key else None
    except Exception:  # noqa: BLE001
        return None


async def generate_image(
    document_id: str, prompt: str, *, aspect: str = "16:9",
) -> GenerateResult:
    _enforce_outbound_boundary(document_id, prompt)
    key = _api_key()
    if not key:
        return GenerateResult(ok=False, error="MINIMAX_API_KEY not configured")
    body = {
        "model": "image-01",
        "prompt": prompt,
        "aspect_ratio": aspect,
        "response_format": "base64",
        "n": 1,
    }
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                _IMAGE_URL,
                json=body,
                headers={"Authorization": f"Bearer {key}"},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return GenerateResult(ok=False, error=f"http: {exc}")
    except Exception as exc:  # noqa: BLE001
        return GenerateResult(ok=False, error=f"exception: {exc}")

    # MiniMax returns {"data": {"image_base64": [...]}, ...} or similar.
    # Tolerate shape variations across provider versions.
    b64 = _extract_image_base64(data)
    if not b64:
        return GenerateResult(
            ok=False,
            error=f"no image in response: {str(data)[:200]}",
        )
    try:
        png = base64.b64decode(b64)
    except Exception as exc:  # noqa: BLE001
        return GenerateResult(ok=False, error=f"base64 decode: {exc}")

    filename = f"image-{int(time.time())}.png"
    canvas_store.write(document_id, filename, png)
    return GenerateResult(ok=True, filename=filename, mime_type="image/png")


def _extract_image_base64(payload: dict) -> str | None:
    # Common shapes: {"data": {"image_base64": ["..."]}}
    data = payload.get("data")
    if isinstance(data, dict):
        arr = data.get("image_base64")
        if isinstance(arr, list) and arr:
            return str(arr[0])
        single = data.get("image_base64_string") or data.get("image_base64")
        if isinstance(single, str):
            return single
    # Alternative: top-level image_base64
    if isinstance(payload.get("image_base64"), list):
        return str(payload["image_base64"][0])
    # Alternative: {"images": [{"image_base64": "..."}]}
    images = payload.get("images")
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, dict):
            for k in ("image_base64", "b64_json", "base64"):
                if k in first and isinstance(first[k], str):
                    return first[k]
    return None


async def generate_music(
    document_id: str, prompt: str, *, duration: int = 30,
) -> GenerateResult:
    _enforce_outbound_boundary(document_id, prompt)
    key = _api_key()
    if not key:
        return GenerateResult(ok=False, error="MINIMAX_API_KEY not configured")
    body = {
        "model": "music-01",
        "prompt": prompt,
        "duration": duration,
        "sample_rate": 44100,
        "bitrate": 256000,
        "format": "mp3",
    }
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            resp = await client.post(
                _MUSIC_URL,
                json=body,
                headers={"Authorization": f"Bearer {key}"},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return GenerateResult(ok=False, error=f"http: {exc}")
    except Exception as exc:  # noqa: BLE001
        return GenerateResult(ok=False, error=f"exception: {exc}")

    # MiniMax music returns hex-encoded audio bytes in data.audio.
    audio_hex = None
    d = data.get("data")
    if isinstance(d, dict):
        audio_hex = d.get("audio")
    if not audio_hex:
        return GenerateResult(
            ok=False,
            error=f"no audio in response: {str(data)[:200]}",
        )
    try:
        mp3 = bytes.fromhex(audio_hex) if all(c in "0123456789abcdefABCDEF" for c in audio_hex[:8]) else base64.b64decode(audio_hex)
    except Exception as exc:  # noqa: BLE001
        return GenerateResult(ok=False, error=f"audio decode: {exc}")

    filename = f"music-{int(time.time())}.mp3"
    canvas_store.write(document_id, filename, mp3)
    return GenerateResult(ok=True, filename=filename, mime_type="audio/mpeg")


async def generate_video(
    document_id: str, prompt: str, *, model: str = "T2V-01",
) -> GenerateResult:
    """Video generation is async on MiniMax's side — create a task, poll."""
    _enforce_outbound_boundary(document_id, prompt)
    key = _api_key()
    if not key:
        return GenerateResult(ok=False, error="MINIMAX_API_KEY not configured")
    headers = {"Authorization": f"Bearer {key}"}
    body = {"model": model, "prompt": prompt}
    try:
        async with httpx.AsyncClient(timeout=600) as client:
            # 1. Create task
            resp = await client.post(_VIDEO_CREATE_URL, json=body, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
            task_id = payload.get("task_id")
            if not task_id:
                return GenerateResult(
                    ok=False,
                    error=f"no task_id in response: {str(payload)[:200]}",
                )

            # 2. Poll for completion (up to ~3 min)
            file_id: str | None = None
            for _ in range(60):
                await asyncio.sleep(5)
                q = await client.get(
                    _VIDEO_QUERY_URL,
                    params={"task_id": task_id},
                    headers=headers,
                )
                q.raise_for_status()
                qp = q.json()
                status = qp.get("status")
                if status == "Success":
                    file_id = qp.get("file_id")
                    break
                if status in {"Fail", "Failed"}:
                    return GenerateResult(
                        ok=False,
                        error=f"video task failed: {str(qp)[:200]}",
                    )
            if not file_id:
                return GenerateResult(ok=False, error="video task timed out")

            # 3. Retrieve file URL + download
            fi = await client.get(
                _VIDEO_FILE_URL,
                params={"file_id": file_id},
                headers=headers,
            )
            fi.raise_for_status()
            fip = fi.json()
            url = fip.get("file", {}).get("download_url") or fip.get("download_url")
            if not url:
                return GenerateResult(
                    ok=False,
                    error=f"no download_url: {str(fip)[:200]}",
                )
            dl = await client.get(url)
            dl.raise_for_status()
            mp4 = dl.content
    except httpx.HTTPError as exc:
        return GenerateResult(ok=False, error=f"http: {exc}")
    except Exception as exc:  # noqa: BLE001
        return GenerateResult(ok=False, error=f"exception: {exc}")

    filename = f"video-{int(time.time())}.mp4"
    canvas_store.write(document_id, filename, mp4)
    return GenerateResult(ok=True, filename=filename, mime_type="video/mp4")
