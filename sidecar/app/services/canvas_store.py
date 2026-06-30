"""Per-session artifact scratchpad.

The pi agent (or the multimodal generators) writes files here; the
frontend's Canvas tab lists + renders them. Each document session gets
its own directory under the temp root, sandboxed by filename.
"""

from __future__ import annotations

import mimetypes
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_ROOT = Path(tempfile.gettempdir()) / "cloak-canvas"
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


@dataclass(frozen=True)
class Artifact:
    filename: str
    mime_type: str
    size: int
    created_at: float  # unix ts


def _session_dir(document_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", document_id)[:80]
    d = _ROOT / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def _check_name(name: str) -> None:
    if not _SAFE_FILENAME.match(name):
        raise ValueError(
            f"invalid filename: {name!r} — must match [A-Za-z0-9._-]+, ≤120 chars"
        )


def write(document_id: str, filename: str, content: bytes) -> Artifact:
    _check_name(filename)
    d = _session_dir(document_id)
    p = d / filename
    p.write_bytes(content)
    return Artifact(
        filename=filename,
        mime_type=guess_mime(filename),
        size=len(content),
        created_at=p.stat().st_mtime,
    )


def list_artifacts(document_id: str) -> list[Artifact]:
    d = _session_dir(document_id)
    items: list[Artifact] = []
    for p in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime):
        if not p.is_file():
            continue
        try:
            stat = p.stat()
            items.append(Artifact(
                filename=p.name,
                mime_type=guess_mime(p.name),
                size=stat.st_size,
                created_at=stat.st_mtime,
            ))
        except OSError:
            continue
    return items


def read(document_id: str, filename: str) -> bytes:
    _check_name(filename)
    d = _session_dir(document_id)
    p = d / filename
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(filename)
    return p.read_bytes()


def clear(document_id: str) -> int:
    d = _session_dir(document_id)
    removed = 0
    for p in d.iterdir():
        if p.is_file():
            try:
                p.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def session_path(document_id: str) -> str:
    """Absolute path to the per-session scratchpad, for use in the agent
    system prompt so it knows where to write files."""
    return str(_session_dir(document_id).resolve())


def guess_mime(filename: str) -> str:
    mt, _ = mimetypes.guess_type(filename)
    if mt:
        return mt
    ext = os.path.splitext(filename)[1].lower()
    return {
        ".md": "text/markdown",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(ext, "application/octet-stream")
