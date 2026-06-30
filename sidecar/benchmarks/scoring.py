"""Span-level precision / recall / F1 scoring for the redaction benchmark.

Matching is char-overlap with type equality, one gold span to at most one
prediction (greedy). Overlap (not exact match) is the right metric here: for
redaction what matters is that a detected span *covers* the sensitive value,
not that boundaries align to the character.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    entity_type: str


def spans_overlap(a: Span, b: Span) -> bool:
    return a.start < b.end and b.start < a.end


@dataclass(frozen=True)
class TypeScore:
    entity_type: str
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else 0.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0


def score_document(gold: list[Span], predicted: list[Span]) -> dict[str, list[int]]:
    """Return ``{entity_type: [tp, fp, fn]}`` for one document."""
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    used_gold: set[int] = set()

    for pred in predicted:
        match_index: int | None = None
        for index, gold_span in enumerate(gold):
            if index in used_gold:
                continue
            if gold_span.entity_type == pred.entity_type and spans_overlap(gold_span, pred):
                match_index = index
                break
        if match_index is not None:
            used_gold.add(match_index)
            counts[pred.entity_type][0] += 1  # true positive
        else:
            counts[pred.entity_type][1] += 1  # false positive

    for index, gold_span in enumerate(gold):
        if index not in used_gold:
            counts[gold_span.entity_type][2] += 1  # false negative

    return counts


def aggregate(per_doc: list[dict[str, list[int]]]) -> dict[str, TypeScore]:
    """Sum per-document counts into per-type scores."""
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for doc in per_doc:
        for entity_type, (tp, fp, fn) in doc.items():
            totals[entity_type][0] += tp
            totals[entity_type][1] += fp
            totals[entity_type][2] += fn
    return {
        entity_type: TypeScore(entity_type, tp, fp, fn)
        for entity_type, (tp, fp, fn) in sorted(totals.items())
    }


def micro_average(scores: dict[str, TypeScore]) -> TypeScore:
    tp = sum(s.tp for s in scores.values())
    fp = sum(s.fp for s in scores.values())
    fn = sum(s.fn for s in scores.values())
    return TypeScore("__micro__", tp, fp, fn)


def false_positive_rate(scores: dict[str, TypeScore]) -> float:
    """Share of predictions that matched no gold span, across all types."""
    tp = sum(s.tp for s in scores.values())
    fp = sum(s.fp for s in scores.values())
    total = tp + fp
    return fp / total if total else 0.0
