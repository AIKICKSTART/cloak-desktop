from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from app.config import settings
from app.services.mapping_vault import Vault

Source = Literal["rule", "model", "rule+model", "manual"]

SourceFormat = Literal["pdf", "docx", "xlsx"]


@dataclass
class Segment:
    segment_id: str
    type: str
    text: str


@dataclass
class OcrLine:
    """One line of OCR output with its PDF-point bounding box.

    Captured during ``extract_via_ocr`` so the chip endpoint can locate
    entities on scanned PDFs where ``page.search_for`` finds nothing
    (no text layer to search).
    """

    page: int  # 1-indexed
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass(frozen=True)
class RectMark:
    """A user-drawn redaction rectangle in PDF-point coordinates.

    Populated by the ``/api/pii/mark-rect`` endpoint; consumed by
    pdf_editor for burn-in and pii_chips for overlay rendering. Frozen
    because every consumer treats it as an identity value.
    """

    page: int  # 1-indexed
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class Replacement:
    placeholder: str
    entity_type: str
    original: str
    confidence: float
    source: Source
    # "swap" = replaced with a synthetic placeholder; "retain" = passed
    # through to the LLM unchanged (calc-critical values).
    policy: Literal["swap", "retain"] = "swap"
    rects: list[RectMark] | None = None


@dataclass
class FormFieldRecord:
    name: str
    value: str
    entity_type: str
    source: str  # "acroform" | "adobe_export" | "xfa"


@dataclass
class Session:
    document_id: str
    filename: str
    pdf_bytes: bytes
    # PDF / DOCX / XLSX. PDF remains the default for back-compat with
    # existing call sites that build sessions inline (tests, demos).
    source_format: SourceFormat = "pdf"
    # When set (for uploads that were spilled to disk by SessionStore),
    # the bytes on disk are authoritative — ``pdf_bytes`` is kept for
    # back-compat but consumers may read ``pdf_path`` directly for
    # streaming scenarios. For DOCX/XLSX uploads this is the office-doc
    # bytes path; the field name is historical.
    pdf_path: Path | None = None
    # Set when the session was created from the demo library — lets the
    # workspace load pre-built transformed / synthesized variant PDFs.
    demo_slug: str | None = None
    # Remote chat is opt-in. Public uploads can still run the local redaction
    # pipeline, but model-backed chat is enabled only for trusted demo launches
    # or local desktop uploads that already passed the sidecar bearer token.
    chat_allowed: bool = False
    segments: list[Segment] = field(default_factory=list)
    ocr_lines: list[OcrLine] = field(default_factory=list)
    form_fields: list[FormFieldRecord] = field(default_factory=list)
    replacements: list[Replacement] = field(default_factory=list)
    transformed_text: str = ""
    type_counters: dict[str, int] = field(default_factory=dict)
    synthesized_text: str = ""

    # Mapping vault — raw PII-bearing dicts live as AES-GCM ciphertext
    # between requests (see ``seal_mappings``); property accessors
    # transparently unseal on read and clear the sealed blob on write.
    # ``repr=False`` so an accidental ``repr(session)`` doesn't echo
    # originals back to a log.
    _plain_forward: dict[str, str] | None = field(default=None, repr=False)
    _sealed_forward: bytes | None = field(default=None, repr=False)
    _plain_reverse: dict[str, str] | None = field(default=None, repr=False)
    _sealed_reverse: bytes | None = field(default=None, repr=False)

    # TTL bookkeeping — monotonic so a wall-clock adjustment can't
    # accidentally evict a live session or resurrect a stale one.
    created_at: float = field(default_factory=time.monotonic, repr=False)
    last_accessed: float = field(default_factory=time.monotonic, repr=False)

    # L3 LLM detector telemetry — populated by ``replace_session`` when L3
    # runs. Surfaced to the frontend via the Pipeline Status chip.
    llm_detector_ran: bool = False
    llm_detector_reachable: bool = False
    llm_detector_error: str | None = None
    llm_detector_count: int = 0

    # L2.5 GLiNER detector telemetry.
    gliner_detector_ran: bool = False
    gliner_detector_reachable: bool = False
    gliner_detector_error: str | None = None
    gliner_detector_count: int = 0

    # Cached per-variant PDF bytes for arbitrary uploaded sessions. The
    # variant endpoint renders these on first request using PyMuPDF
    # overlay and caches here so the second tab-switch is instant.
    rendered_variants: dict[str, bytes] = field(default_factory=dict)

    # Set to True once the user has manually marked or unmarked anything
    # on a demo-library session. The variant endpoint uses this flag to
    # switch from pre-built PDFs to live PyMuPDF rendering so the user's
    # edits actually show up.
    custom_edits: bool = False

    # ---- mapping-vault-backed properties -----------------------------

    @property
    def placeholder_to_synthetic(self) -> dict[str, str]:
        if self._plain_forward is None:
            if self._sealed_forward is None:
                self._plain_forward = {}
            else:
                self._plain_forward = _vault.unseal(
                    self._sealed_forward, session_id=self.document_id
                )
        return self._plain_forward

    @placeholder_to_synthetic.setter
    def placeholder_to_synthetic(self, value: dict[str, str]) -> None:
        self._plain_forward = dict(value)
        self._sealed_forward = None

    @property
    def value_to_placeholder(self) -> dict[str, str]:
        if self._plain_reverse is None:
            if self._sealed_reverse is None:
                self._plain_reverse = {}
            else:
                self._plain_reverse = _vault.unseal(
                    self._sealed_reverse, session_id=self.document_id
                )
        return self._plain_reverse

    @value_to_placeholder.setter
    def value_to_placeholder(self, value: dict[str, str]) -> None:
        self._plain_reverse = dict(value)
        self._sealed_reverse = None

    def seal_mappings(self) -> None:
        """Move plaintext mapping dicts into AES-GCM-sealed blobs.

        Empty dicts produce no sealed blob — the point is to keep idle
        sessions lean. Non-empty dicts become ciphertext, and the
        plaintext cache is dropped so an idle heap dump sees only
        ciphertext until the next property access re-opens it.
        """
        if self._plain_forward is not None:
            if self._plain_forward:
                self._sealed_forward = _vault.seal(self._plain_forward, session_id=self.document_id)
            else:
                self._sealed_forward = None
            self._plain_forward = None
        if self._plain_reverse is not None:
            if self._plain_reverse:
                self._sealed_reverse = _vault.seal(self._plain_reverse, session_id=self.document_id)
            else:
                self._sealed_reverse = None
            self._plain_reverse = None


_vault = Vault()


class SessionStore:
    """In-memory session registry with disk-backed upload storage.

    Sessions are keyed by document_id and live for the process lifetime
    (single uvicorn worker). The uploaded PDF bytes are additionally
    spilled to ``settings.upload_dir`` so the bytes are recoverable
    across a sidecar restart and the VPS has an explicit, bounded place
    to hold user uploads rather than relying only on RAM.
    """

    def __init__(
        self,
        upload_dir: Path | None = None,
        *,
        ttl_seconds: float = 1800.0,
        seal_idle_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()
        self._upload_dir = upload_dir or settings.upload_dir
        self._upload_dir.mkdir(parents=True, exist_ok=True)
        self._ttl_seconds = ttl_seconds
        self._seal_idle_seconds = seal_idle_seconds
        self._clock = clock

    @property
    def upload_dir(self) -> Path:
        return self._upload_dir

    def create(
        self,
        filename: str,
        pdf_bytes: bytes,
        *,
        demo_slug: str | None = None,
        chat_allowed: bool = False,
        source_format: SourceFormat = "pdf",
    ) -> Session:
        with self._lock:
            self._gc_locked()
            document_id = f"doc_{uuid4().hex[:12]}"
            ext = {"pdf": "pdf", "docx": "docx", "xlsx": "xlsx"}[source_format]
            pdf_path = self._upload_dir / f"{document_id}.{ext}"
            try:
                pdf_path.write_bytes(pdf_bytes)
            except OSError:
                # If disk is unavailable for any reason, still create the
                # session in-memory — the demo flow should not hard-fail.
                pdf_path = None  # type: ignore[assignment]
            now = self._clock()
            session = Session(
                document_id=document_id,
                filename=filename,
                pdf_bytes=pdf_bytes,
                source_format=source_format,
                pdf_path=pdf_path,
                demo_slug=demo_slug,
                chat_allowed=chat_allowed,
                created_at=now,
                last_accessed=now,
            )
            self._sessions[document_id] = session
            return session

    def get(self, document_id: str) -> Session | None:
        with self._lock:
            session = self._sessions.get(document_id)
            if session is not None:
                session.last_accessed = self._clock()
            return session

    def gc(self) -> int:
        """Evict past-TTL sessions + seal idle ones. Returns evict count."""
        with self._lock:
            return self._gc_locked()

    def _gc_locked(self) -> int:
        now = self._clock()
        evicted = 0
        for document_id, session in list(self._sessions.items()):
            if now - session.last_accessed >= self._ttl_seconds:
                del self._sessions[document_id]
                # The raw upload must not outlive its session on disk —
                # best-effort unlink; a locked/missing file never blocks GC.
                if session.pdf_path is not None:
                    try:
                        session.pdf_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                evicted += 1
            elif now - session.last_accessed >= self._seal_idle_seconds:
                session.seal_mappings()
        return evicted


store = SessionStore()
