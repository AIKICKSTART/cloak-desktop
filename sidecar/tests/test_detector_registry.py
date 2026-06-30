"""DET-00 - pin the deliberate decision that Presidio's four built-in AU
recognizers remain OFF.

Two failure modes this guards against:
  1. An upgrade to presidio-analyzer silently re-enables its built-in AU
     recognizers (this default flipped off in v2.2.359, but a later release
     could reverse it).
  2. A contributor assumes Presidio's AU recognizers are "free coverage" and
     adds them to ``_analyzer()`` without realising they collide with L1+L1.5.

If either happens, detection of TFN/ABN/ACN/Medicare would be routed through
two paths with different scoring, making the L1.5 downgrade unreliable.
"""
from __future__ import annotations

from app.services.detector import _analyzer

# Class names of Presidio's built-in AU recognizers. Kept as a plain string
# set so this test does not need to import the Presidio AU classes - the
# absence of those imports *is* the point.
_PRESIDIO_AU_BUILTINS: frozenset[str] = frozenset({
    "AuAbnRecognizer",
    "AuAcnRecognizer",
    "AuTfnRecognizer",
    "AuMedicareRecognizer",
})


def _registered_recognizer_class_names() -> set[str]:
    analyzer = _analyzer()
    return {type(r).__name__ for r in analyzer.registry.recognizers}


def test_presidio_au_builtins_not_registered() -> None:
    """Regression guard for DET-00. See docstring at module top."""
    registered = _registered_recognizer_class_names()
    overlap = registered & _PRESIDIO_AU_BUILTINS
    assert not overlap, (
        "Presidio's built-in AU recognizers must stay disabled - they "
        f"collide with L1+L1.5. Found: {sorted(overlap)}"
    )


def test_expected_custom_recognizers_registered() -> None:
    """Positive smoke - our four custom recognizers ARE present."""
    registered = _registered_recognizer_class_names()
    # Presidio wraps our PatternRecognizer instances with the same class name,
    # so we key on supported_entities to identify them.
    analyzer = _analyzer()
    entity_coverage = set()
    for recognizer in analyzer.registry.recognizers:
        entity_coverage.update(recognizer.supported_entities)
    # Our four custom recognizers each contribute one of these entity types.
    for expected in ("AU_ADDRESS", "ACCOUNT_NUMBER", "SPACED_PERSON", "ORGANIZATION"):
        assert expected in entity_coverage, (
            f"Custom recognizer contributing {expected!r} is missing. "
            f"Registered classes: {sorted(registered)}"
        )
