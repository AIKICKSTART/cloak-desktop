"""Invariants for the Phase 4 Replacement.rects extension."""

from __future__ import annotations

import pytest

from app.session import Replacement, RectMark


def test_rectmark_is_frozen():
    rm = RectMark(page=1, x0=10, y0=20, x1=100, y1=40)
    with pytest.raises((AttributeError, Exception)):
        rm.page = 2  # frozen dataclass must refuse mutation


def test_replacement_rects_default_is_none():
    r = Replacement(
        placeholder="{{PERSON_1}}", entity_type="person",
        original="Jane", confidence=1.0, source="manual",
    )
    assert r.rects is None, "existing call sites must be unaffected"


def test_replacement_can_carry_rects_with_empty_original():
    rects = [RectMark(page=1, x0=10, y0=20, x1=100, y1=40)]
    r = Replacement(
        placeholder="{{CUSTOM_1}}", entity_type="custom",
        original="", confidence=1.0, source="manual",
        rects=rects,
    )
    assert r.original == ""
    assert r.rects == rects
    assert r.rects[0].page == 1
