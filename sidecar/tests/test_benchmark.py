"""Benchmark harness tests.

Pure scoring/taxonomy units always run. The end-to-end regression runs the
bundled offline sample through the real detector and locks an email-detection
floor (regex L1 is deterministic, so this guards against regressions without
depending on optional ML model availability).
"""

from __future__ import annotations

from benchmarks.loaders import load_sample
from benchmarks.run import build_report
from benchmarks.scoring import (
    Span,
    aggregate,
    false_positive_rate,
    score_document,
    spans_overlap,
)
from benchmarks.taxonomy import map_label, relevant_types


def test_spans_overlap() -> None:
    assert spans_overlap(Span(0, 5, "email"), Span(3, 8, "email"))
    assert not spans_overlap(Span(0, 5, "email"), Span(5, 8, "email"))


def test_score_document_counts_tp_fp_fn() -> None:
    gold = [Span(0, 10, "person"), Span(20, 30, "email")]
    pred = [Span(2, 9, "person"), Span(40, 50, "phone")]
    counts = score_document(gold, pred)
    assert counts["person"] == [1, 0, 0]  # overlapping same-type -> TP
    assert counts["phone"] == [0, 1, 0]  # unmatched prediction -> FP
    assert counts["email"] == [0, 0, 1]  # unmatched gold -> FN


def test_type_mismatch_is_not_a_match() -> None:
    counts = score_document([Span(0, 10, "person")], [Span(0, 10, "organization")])
    assert counts["person"] == [0, 0, 1]
    assert counts["organization"] == [0, 1, 0]


def test_aggregate_and_metrics() -> None:
    scores = aggregate(
        [
            {"email": [4, 1, 0]},
            {"email": [4, 0, 2]},
        ]
    )
    email = scores["email"]
    assert email.tp == 8
    assert email.fp == 1
    assert email.fn == 2
    assert abs(email.precision - 8 / 9) < 1e-6
    assert abs(email.recall - 8 / 10) < 1e-6


def test_false_positive_rate() -> None:
    scores = aggregate([{"email": [8, 2, 0]}])
    assert abs(false_positive_rate(scores) - 0.2) < 1e-6


def test_taxonomy_mapping() -> None:
    assert map_label("ai4privacy", "EMAIL") == "email"
    assert map_label("conll2003", "PER") == "person"
    assert map_label("i2b2", "DOCTOR") == "person"
    assert map_label("ai4privacy", "JOBTITLE") is None
    assert "person" in relevant_types("ai4privacy")
    assert None not in relevant_types("ai4privacy")  # type: ignore[comparison-overlap]


def test_sample_loads_with_resolved_spans() -> None:
    docs = load_sample()
    assert len(docs) == 10
    # Every resolved span should slice back to a non-empty substring.
    for doc in docs:
        for span in doc.spans:
            assert 0 <= span.start < span.end <= len(doc.text)
    assert any(span.entity_type == "email" for doc in docs for span in doc.spans)


def test_email_detection_regression_floor() -> None:
    report = build_report(load_sample(), "ai4privacy")
    assert report["documents"] == 10
    email = report["perType"].get("email")
    assert email is not None, report["perType"]
    # Regex L1 is deterministic; require near-perfect email detection.
    assert email["recall"] >= 0.8, report
    assert email["precision"] >= 0.8, report
    assert email["f1"] >= 0.8, report
