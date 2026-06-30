"""Dataset loaders → ``GoldDoc`` list in the Cloak taxonomy.

Large datasets (AI4Privacy, CoNLL-2003) load lazily via the optional
``datasets`` package; if it is not installed the loader raises a clear,
actionable error rather than failing obscurely. The bundled JSONL sample needs
no extra dependency so the harness and its tests run fully offline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from benchmarks.scoring import Span
from benchmarks.taxonomy import map_label

SAMPLES_DIR = Path(__file__).parent / "samples"


@dataclass(frozen=True)
class GoldDoc:
    text: str
    spans: tuple[Span, ...]


def _require_datasets():  # type: ignore[no-untyped-def]
    try:
        import datasets  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on optional dep
        raise RuntimeError(
            "The 'datasets' package is required for this loader. "
            "Install it with: uv pip install datasets"
        ) from exc
    return datasets


def load_value_labelled_jsonl(path: Path, dataset: str) -> list[GoldDoc]:
    """Load the bundled value+label JSONL format.

    Each line: ``{"text": str, "entities": [{"value": str, "label": str}]}``.
    Offsets are resolved by locating each value in the text (first occurrence
    not already claimed), so authoring the fixture needs no manual offsets.
    """
    docs: list[GoldDoc] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        text = row["text"]
        spans: list[Span] = []
        claimed: list[tuple[int, int]] = []
        for entity in row.get("entities", []):
            mapped = map_label(dataset, entity["label"])
            if mapped is None:
                continue
            start = _find_unclaimed(text, entity["value"], claimed)
            if start < 0:
                continue
            end = start + len(entity["value"])
            claimed.append((start, end))
            spans.append(Span(start, end, mapped))
        docs.append(GoldDoc(text=text, spans=tuple(spans)))
    return docs


def _find_unclaimed(text: str, value: str, claimed: list[tuple[int, int]]) -> int:
    start = text.find(value)
    while start >= 0:
        end = start + len(value)
        if not any(s < end and start < e for s, e in claimed):
            return start
        start = text.find(value, start + 1)
    return -1


def load_sample() -> list[GoldDoc]:
    """The bundled offline fixture (AI4Privacy label vocabulary)."""
    return load_value_labelled_jsonl(SAMPLES_DIR / "ai4privacy_sample.jsonl", "ai4privacy")


def load_ai4privacy(limit: int | None = None, split: str = "validation") -> list[GoldDoc]:
    """AI4Privacy PII-masking-200k via HuggingFace ``datasets`` (lazy)."""
    datasets = _require_datasets()
    data = datasets.load_dataset("ai4privacy/pii-masking-200k", split=split)
    docs: list[GoldDoc] = []
    for index, row in enumerate(data):
        if limit is not None and index >= limit:
            break
        text = row.get("source_text") or row.get("unmasked_text") or ""
        spans: list[Span] = []
        for mask in row.get("privacy_mask", []) or []:
            mapped = map_label("ai4privacy", str(mask.get("label", "")))
            if mapped is None:
                continue
            start = int(mask.get("start", -1))
            end = int(mask.get("end", -1))
            if 0 <= start < end <= len(text):
                spans.append(Span(start, end, mapped))
        docs.append(GoldDoc(text=text, spans=tuple(spans)))
    return docs


def load_conll2003(limit: int | None = None, split: str = "validation") -> list[GoldDoc]:
    """CoNLL-2003 NER via HuggingFace ``datasets`` (lazy). Rebuilds char spans
    from token tags."""
    datasets = _require_datasets()
    data = datasets.load_dataset("conll2003", split=split)
    tag_names = data.features["ner_tags"].feature.names
    docs: list[GoldDoc] = []
    for index, row in enumerate(data):
        if limit is not None and index >= limit:
            break
        tokens: list[str] = row["tokens"]
        tags = [tag_names[t] for t in row["ner_tags"]]
        text_parts: list[str] = []
        offsets: list[tuple[int, int]] = []
        cursor = 0
        for token in tokens:
            if text_parts:
                cursor += 1  # joining space
            offsets.append((cursor, cursor + len(token)))
            cursor += len(token)
            text_parts.append(token)
        text = " ".join(text_parts)
        spans = _spans_from_bio(tags, offsets, "conll2003")
        docs.append(GoldDoc(text=text, spans=tuple(spans)))
    return docs


def _spans_from_bio(
    tags: list[str], offsets: list[tuple[int, int]], dataset: str
) -> list[Span]:
    spans: list[Span] = []
    start_char: int | None = None
    end_char = 0
    current: str | None = None

    def flush() -> None:
        nonlocal start_char, current
        if start_char is not None and current is not None:
            mapped = map_label(dataset, current)
            if mapped is not None:
                spans.append(Span(start_char, end_char, mapped))
        start_char, current = None, None

    for tag, (s, e) in zip(tags, offsets, strict=True):
        if tag == "O" or "-" not in tag:
            flush()
            continue
        prefix, label = tag.split("-", 1)
        if prefix == "B" or label != current:
            flush()
            start_char, current = s, label
        end_char = e
    flush()
    return spans


def load_span_jsonl(path: Path, dataset: str) -> list[GoldDoc]:
    """Generic loader for Presidio / i2b2 exports as JSONL with explicit spans.

    Each line: ``{"text": str, "spans": [{"start": int, "end": int,
    "label": str}]}``. Use this after exporting the credentialed i2b2/n2c2 set
    or a Presidio evaluator dump to JSONL.
    """
    docs: list[GoldDoc] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        text = row["text"]
        spans: list[Span] = []
        for entry in row.get("spans", []):
            mapped = map_label(dataset, str(entry["label"]))
            if mapped is None:
                continue
            start, end = int(entry["start"]), int(entry["end"])
            if 0 <= start < end <= len(text):
                spans.append(Span(start, end, mapped))
        docs.append(GoldDoc(text=text, spans=tuple(spans)))
    return docs
