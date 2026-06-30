"""L2.5 — GLiNER detector wrapper coverage.

The real model is ~250 MB and gated by ``settings.enable_gliner_detector``
(autouse fixture in conftest keeps it off). These tests exercise the
wrapper in isolation by monkeypatching :func:`_load_model` — no network,
no download — so the business-label mapping, chunking, and failure modes
are all pinned down.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services import gliner_detector as gd


@pytest.fixture(autouse=True)
def _clear_model_cache() -> None:
    # `_load_model` is `@lru_cache(maxsize=1)`; clear it so every test
    # gets the monkeypatched version it expects.
    gd._load_model.cache_clear()


class _FakeModel:
    """Stand-in for the real GLiNER model.

    ``entities_per_call`` is the list returned to each ``predict_entities``
    invocation (one list per chunk). ``raise_on_predict`` forces the
    inference-exception branch.
    """

    def __init__(
        self,
        entities_per_call: list[list[dict[str, Any]]] | None = None,
        raise_on_predict: bool = False,
    ) -> None:
        self._queue = entities_per_call or [[]]
        self._raise = raise_on_predict
        self.calls: list[tuple[str, list[str], float]] = []

    def predict_entities(
        self, text: str, labels: list[str], threshold: float = 0.5,
    ) -> list[dict[str, Any]]:
        self.calls.append((text, labels, threshold))
        if self._raise:
            raise RuntimeError("synthetic failure")
        if not self._queue:
            return []
        return self._queue.pop(0)


def test_empty_text_returns_unreachable() -> None:
    out = gd.detect_with_gliner("")
    assert out.reachable is False
    assert out.detections == []
    assert out.error == "empty_text"
    assert out.count == 0


def test_whitespace_only_returns_unreachable() -> None:
    out = gd.detect_with_gliner("   \n\t  ")
    assert out.reachable is False
    assert out.error == "empty_text"


def test_model_unavailable_returns_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gd, "_load_model", lambda: None)
    out = gd.detect_with_gliner("Claim lodged by John Smith today.")
    assert out.reachable is False
    assert out.error == "model_unavailable"


def test_happy_path_maps_labels_to_business_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "Claim by John Smith, email john@example.com, phone +61 412 345 678."
    person_start = text.index("John Smith")
    person_end = person_start + len("John Smith")
    email_start = text.index("john@example.com")
    email_end = email_start + len("john@example.com")
    phone_start = text.index("+61 412 345 678")
    phone_end = phone_start + len("+61 412 345 678")

    fake = _FakeModel([
        [
            {"label": "person", "start": person_start, "end": person_end, "score": 0.92},
            {"label": "email", "start": email_start, "end": email_end, "score": 0.87},
            {"label": "phone number", "start": phone_start, "end": phone_end, "score": 0.81},
        ]
    ])
    monkeypatch.setattr(gd, "_load_model", lambda: fake)

    out = gd.detect_with_gliner(text)
    assert out.reachable is True
    assert out.error is None
    types = sorted(d.entity_type for d in out.detections)
    assert types == ["email", "person", "phone"]
    # Business-label mapping preserves exact span text.
    by_type = {d.entity_type: d.text for d in out.detections}
    assert by_type["person"] == "John Smith"
    assert by_type["email"] == "john@example.com"
    assert by_type["phone"] == "+61 412 345 678"
    # Scores clamped to [0.5, 0.99].
    assert all(0.5 <= d.score <= 0.99 for d in out.detections)


def test_unknown_labels_are_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "Referenced project Dragonfly is out of scope."
    fake = _FakeModel([
        [
            # Not in _LABEL_MAP — must be dropped silently.
            {"label": "project_codename", "start": 0, "end": 9, "score": 0.9},
            # Empty label after strip — also dropped.
            {"label": "   ", "start": 0, "end": 5, "score": 0.9},
        ]
    ])
    monkeypatch.setattr(gd, "_load_model", lambda: fake)

    out = gd.detect_with_gliner(text)
    assert out.reachable is True
    assert out.detections == []


def test_zero_length_span_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "John was here."
    fake = _FakeModel([
        [
            {"label": "person", "start": 0, "end": 0, "score": 0.9},
            {"label": "person", "start": 5, "end": 3, "score": 0.9},
        ]
    ])
    monkeypatch.setattr(gd, "_load_model", lambda: fake)

    out = gd.detect_with_gliner(text)
    assert out.reachable is True
    assert out.detections == []


def test_duplicate_spans_deduplicated_across_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Long text (> 1800 chars) triggers the chunking path with 200-char
    # overlap. If the same (start,end) span is reported in two chunks it
    # must only land once.
    filler = "Lorem ipsum dolor sit amet. " * 80  # ~2240 chars
    text = filler + "Contact: John Smith."
    person_start = text.index("John Smith")
    person_end = person_start + len("John Smith")

    # Both chunk calls return the same absolute-span entity; the wrapper
    # converts chunk-relative offsets, so we simulate two fakes that would
    # collide after offset adjustment.
    fake = _FakeModel([
        # Chunk 1 (0..1800) — no match.
        [],
        # Chunk 2 (1600..~2260) — entity at relative offset that maps to
        # the person_start..person_end absolute span.
        [
            {
                "label": "person",
                "start": person_start - 1600,
                "end": person_end - 1600,
                "score": 0.88,
            }
        ],
    ])
    monkeypatch.setattr(gd, "_load_model", lambda: fake)

    out = gd.detect_with_gliner(text)
    assert out.reachable is True
    # Exactly one person detection regardless of chunk overlap.
    person_hits = [d for d in out.detections if d.entity_type == "person"]
    assert len(person_hits) == 1
    assert person_hits[0].text == "John Smith"
    # Both chunks were queried.
    assert len(fake.calls) == 2


def test_inference_exception_returns_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeModel(raise_on_predict=True)
    monkeypatch.setattr(gd, "_load_model", lambda: fake)

    out = gd.detect_with_gliner("anything at all")
    assert out.reachable is False
    assert out.detections == []
    assert out.error is not None
    assert out.error.startswith("inference:")
    # Error message is capped at 120 chars per the wrapper.
    assert len(out.error) <= 120


def test_load_model_returns_none_when_gliner_import_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The import guard at the top of :func:`_load_model` must swallow
    ImportError / any exception and return None so the pipeline keeps
    working via L1+L2+L3 on machines without the gliner package."""
    import builtins

    real_import = builtins.__import__

    def _boom(name: str, *a: Any, **kw: Any) -> Any:
        if name == "gliner":
            raise ImportError("simulated missing gliner")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", _boom)
    assert gd._load_model() is None
