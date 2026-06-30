"""Phase 2 — generator registry + collision checker.

Pins the post-refactor invariant: ``phi_mapper.generate_synthetic``
still produces the same output as the pre-Phase-2 Faker bodies (which
are now lifted into :mod:`entity_generators.legacy_faker`), but the
dispatch now flows through a registry so dataset-backed generators in
later phases can register themselves without touching phi_mapper.

The collision gate sits between the generator and the caller: the
first candidate that is equal to the original, or equal to a synthetic
already assigned to another placeholder in the session, gets rejected
and the generator is re-rolled with a bumped salt. After five retries
the gate raises :class:`CollisionRetriesExhausted`.
"""

from __future__ import annotations

import pytest

from app.services.collision_checker import (
    CollisionRetriesExhausted,
    MAX_RETRIES,
    unique_for_session,
)
from app.services.entity_generators import (
    GeneratorContext,
    registry,
    resolve,
)
from app.services.entity_generators import legacy_faker
from app.services.phi_mapper import generate_synthetic
from app.session import Replacement, Session


# ---------------------------------------------------------------------------
# Registry + protocol
# ---------------------------------------------------------------------------


def test_registry_contains_only_dataset_backed_primaries_by_default() -> None:
    """Phase 2 shipped the seam with no primaries. Phases 3-6 add
    dataset-backed primaries which register at import time when their
    data files are present. All other types must still fall through to
    legacy_faker — that's the invariant this test pins."""
    from app.services.entity_generators import _ENV_GUARDED_TYPES
    stray = set(registry) - set(_ENV_GUARDED_TYPES)
    assert stray == set(), (
        f"registry has unexpected primaries outside the dataset-backed "
        f"slots: {stray}"
    )


def test_resolve_falls_back_to_legacy_faker_for_unregistered_types() -> None:
    """Every known type without a dataset-backed primary must resolve
    to the legacy_faker callable — same object identity."""
    for t in [
        "person", "email", "phone", "account", "ssn",
        "tax_id", "business_id", "health_id",
        "identifier", "date",
    ]:
        if t in registry:
            continue  # dataset-backed primary owns this type
        gen = resolve(t)
        assert gen is not None, f"no generator resolved for {t!r}"
        assert gen is legacy_faker.for_type(t)


def test_resolve_falls_back_to_identity_for_unknown_type() -> None:
    gen = resolve("definitely-not-a-known-type")
    # Unknown types fall through to legacy_faker's identifier shape-
    # preserving generator — don't return None.
    assert gen is legacy_faker.for_type("identifier")


def test_registered_generator_overrides_legacy_fallback() -> None:
    sentinel = lambda entity_type, original, ctx: "SENTINEL"
    registry["person"] = sentinel
    try:
        assert resolve("person") is sentinel
    finally:
        registry.pop("person", None)


# ---------------------------------------------------------------------------
# generate_synthetic still deterministic + format-preserving
# ---------------------------------------------------------------------------


def test_generate_synthetic_still_deterministic_after_refactor() -> None:
    a = generate_synthetic("person", "John Smith", session_id="doc_A")
    b = generate_synthetic("person", "John Smith", session_id="doc_A")
    assert a == b
    assert a != "John Smith"


def test_generate_synthetic_still_differs_across_sessions() -> None:
    a = generate_synthetic("person", "John Smith", session_id="doc_A")
    b = generate_synthetic("person", "John Smith", session_id="doc_B")
    assert a != b


def test_generate_synthetic_still_preserves_account_shape() -> None:
    synth = generate_synthetic(
        "account", "1234-5678-9012-3456", session_id="doc_X"
    )
    # Same shape as pre-refactor: 4×4 groups joined by dashes.
    assert len(synth.replace("-", "")) == 16
    assert synth.count("-") == 3


# ---------------------------------------------------------------------------
# Collision checker
# ---------------------------------------------------------------------------


def _session_with(mapping: dict[str, str]) -> Session:
    s = Session(document_id="doc_collide", filename="x.pdf", pdf_bytes=b"")
    s.placeholder_to_synthetic = dict(mapping)
    return s


def test_unique_for_session_rejects_synthetic_equal_to_original() -> None:
    s = _session_with({})
    assert unique_for_session("Jane", "Jane", s) is False


def test_unique_for_session_rejects_synthetic_already_assigned() -> None:
    s = _session_with({"{{PERSON_1}}": "Jane Doe"})
    # Different ORIGINAL, but synthetic collides with Jane Doe's twin.
    assert unique_for_session("Jane Doe", "Bob Jones", s) is False


def test_unique_for_session_accepts_fresh_synthetic() -> None:
    s = _session_with({"{{PERSON_1}}": "Jane Doe"})
    assert unique_for_session("Michael Chen", "Bob Jones", s) is True


def test_unique_for_session_accepts_empty_session() -> None:
    s = _session_with({})
    assert unique_for_session("Anything", "Else", s) is True


def test_unique_for_session_short_circuits_when_original_is_blank() -> None:
    """Rect-only marks (user-drawn rectangles with no selected text)
    have ``original=""``; the collision gate's purpose is defending
    the original value, so an empty original bypasses the gate."""
    s = _session_with({"{{CUSTOM_1}}": ""})
    # Even with a colliding empty twin already present, a new empty
    # original with empty synthetic must still pass.
    assert unique_for_session("", "", s) is True


# ---------------------------------------------------------------------------
# Re-roll path + exhaustion
# ---------------------------------------------------------------------------


def test_generate_synthetic_rerolls_on_collision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the attempt-0 output collides, the dispatcher must bump the
    salt and try again — and return the first candidate that clears."""
    calls: list[str] = []

    def flaky_person(entity_type: str, original: str, ctx: GeneratorContext) -> str:
        # First attempt emits a colliding name; second attempt passes.
        calls.append(entity_type)
        return "COLLIDES" if len(calls) == 1 else "FRESH"

    registry["person"] = flaky_person
    try:
        s = _session_with({"{{PERSON_1}}": "COLLIDES"})
        out = generate_synthetic(
            "person", "Original", session_id=s.document_id, session=s,
        )
    finally:
        registry.pop("person", None)
    assert out == "FRESH"
    assert len(calls) == 2


def test_generate_synthetic_raises_after_max_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def always_collides(entity_type: str, original: str, ctx: GeneratorContext) -> str:
        return "SAME"

    registry["person"] = always_collides
    try:
        s = _session_with({"{{PERSON_1}}": "SAME"})
        with pytest.raises(CollisionRetriesExhausted):
            generate_synthetic(
                "person", "Anything", session_id=s.document_id, session=s,
            )
    finally:
        registry.pop("person", None)


def test_max_retries_is_five_per_plan() -> None:
    # Hard-pinned by the stateful-roaming-pillow plan: "loop with max 5
    # re-rolls before raising". Don't quietly change this.
    assert MAX_RETRIES == 5


# ---------------------------------------------------------------------------
# phi_map_session passes session through for collision checking
# ---------------------------------------------------------------------------


def test_phi_map_session_uses_collision_gate() -> None:
    """Two replacements with different originals must never map to the
    same synthetic in the same session."""
    from app.services.phi_mapper import phi_map_session

    s = Session(document_id="doc_phi", filename="x.pdf", pdf_bytes=b"")
    s.replacements = [
        Replacement(
            placeholder="{{PERSON_1}}", entity_type="person",
            original="Jane Doe", confidence=0.9, source="rule",
        ),
        Replacement(
            placeholder="{{PERSON_2}}", entity_type="person",
            original="Bob Jones", confidence=0.9, source="rule",
        ),
    ]
    s.transformed_text = "{{PERSON_1}} and {{PERSON_2}}"
    mapping = phi_map_session(s)
    twins = list(mapping.values())
    assert len(twins) == len(set(twins)), "collision — two originals share a twin"
    assert mapping["{{PERSON_1}}"] != "Jane Doe"
    assert mapping["{{PERSON_2}}"] != "Bob Jones"
