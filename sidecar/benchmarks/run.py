"""Benchmark runner.

Feeds gold documents through the real detector and reports per-type
precision / recall / F1 plus the overall false-positive rate.

Examples
--------
    python -m benchmarks.run --dataset sample
    python -m benchmarks.run --dataset ai4privacy --limit 500 --out benchmarks/out/ai4privacy.json
    python -m benchmarks.run --dataset i2b2 --path /secure/i2b2.jsonl
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.services.detector import detect
from benchmarks.loaders import (
    GoldDoc,
    load_ai4privacy,
    load_conll2003,
    load_sample,
    load_span_jsonl,
)
from benchmarks.scoring import (
    Span,
    TypeScore,
    aggregate,
    false_positive_rate,
    micro_average,
    score_document,
)
from benchmarks.taxonomy import relevant_types


def evaluate(docs: list[GoldDoc], dataset: str) -> dict[str, TypeScore]:
    """Run detection over every doc and aggregate per-type scores."""
    keep = relevant_types(dataset)
    per_doc = []
    for doc in docs:
        predicted = [
            Span(d.start, d.end, d.entity_type)
            for d in detect(doc.text)
            if d.entity_type in keep
        ]
        per_doc.append(score_document(list(doc.spans), predicted))
    return aggregate(per_doc)


def build_report(docs: list[GoldDoc], dataset: str) -> dict:
    # The bundled "sample" uses the AI4Privacy label vocabulary.
    taxonomy = "ai4privacy" if dataset == "sample" else dataset
    scores = evaluate(docs, taxonomy)
    micro = micro_average(scores)
    return {
        "dataset": dataset,
        "documents": len(docs),
        "perType": {
            t: {
                "precision": round(s.precision, 4),
                "recall": round(s.recall, 4),
                "f1": round(s.f1, 4),
                "tp": s.tp,
                "fp": s.fp,
                "fn": s.fn,
            }
            for t, s in scores.items()
        },
        "micro": {
            "precision": round(micro.precision, 4),
            "recall": round(micro.recall, 4),
            "f1": round(micro.f1, 4),
        },
        "falsePositiveRate": round(false_positive_rate(scores), 4),
    }


def _load(dataset: str, limit: int | None, path: str | None) -> list[GoldDoc]:
    if dataset == "sample":
        return load_sample()
    if dataset == "ai4privacy":
        return load_ai4privacy(limit=limit)
    if dataset == "conll2003":
        return load_conll2003(limit=limit)
    if dataset in {"presidio", "i2b2"}:
        if not path:
            raise SystemExit(f"--path to a span JSONL export is required for '{dataset}'.")
        return load_span_jsonl(Path(path), dataset)
    raise SystemExit(f"Unknown dataset: {dataset}")


def _print_table(report: dict) -> None:
    print(f"\nDataset: {report['dataset']}  ({report['documents']} docs)")
    print(f"{'entity_type':<18}{'P':>8}{'R':>8}{'F1':>8}{'tp':>6}{'fp':>6}{'fn':>6}")
    print("-" * 62)
    for entity_type, s in report["perType"].items():
        print(
            f"{entity_type:<18}{s['precision']:>8.3f}{s['recall']:>8.3f}"
            f"{s['f1']:>8.3f}{s['tp']:>6}{s['fp']:>6}{s['fn']:>6}"
        )
    micro = report["micro"]
    print("-" * 62)
    print(f"{'micro':<18}{micro['precision']:>8.3f}{micro['recall']:>8.3f}{micro['f1']:>8.3f}")
    print(f"false-positive rate: {report['falsePositiveRate']:.3f}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cloak redaction-accuracy benchmark")
    parser.add_argument(
        "--dataset",
        default="sample",
        choices=["sample", "ai4privacy", "conll2003", "presidio", "i2b2"],
    )
    parser.add_argument("--limit", type=int, default=None, help="max documents")
    parser.add_argument("--path", default=None, help="JSONL path for presidio/i2b2")
    parser.add_argument("--out", default=None, help="write JSON report here")
    args = parser.parse_args()

    docs = _load(args.dataset, args.limit, args.path)
    report = build_report(docs, args.dataset)
    _print_table(report)

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
