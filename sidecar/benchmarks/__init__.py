"""Redaction-accuracy benchmark harness.

Feeds gold-labelled documents from industry-standard PII datasets (AI4Privacy
PII-masking-200k, Presidio research evaluator, CoNLL-2003, i2b2/n2c2) through
the real detection path (``app.services.detector.detect``) and reports
span-level precision / recall / F1 and false-positive rate per entity type.

This package is a developer/eval tool — it is NOT bundled into the packaged
sidecar (see pyproject ``[tool.hatch.build.targets.wheel] packages = ["app"]``).
"""
