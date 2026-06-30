"""ASIC-patterned organisation generator (Phase 4).

Composes synthetic AU-flavour organisation names by mechanical
recombination — never by sampling a real ASIC-registered entity.

Shape::

    <stem-compound> <suffix>

``stem-compound`` is one of four compound patterns, picked with weights
tuned so the single-stem form dominates. ``suffix`` is drawn from the
ASIC public statistical summary (Pty Ltd 62%, Pty Limited 11%, Ltd 9%,
etc.).

Determinism: the caller (``phi_mapper.generate_synthetic``) seeds
``ctx.rng`` from HMAC(session_key, original), so a given
``(session, original)`` always produces the same twin.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.services.entity_generators import GeneratorContext

_DATA_DIR = Path(__file__).resolve().parents[3] / "data"
STEMS_PATH = _DATA_DIR / "org_stems.json"
SUFFIX_WEIGHTS_PATH = _DATA_DIR / "org_suffix_distribution.json"


def _load_stems() -> tuple[list[str], list[str], list[int]]:
    data = json.loads(STEMS_PATH.read_text(encoding="utf-8"))
    return (
        list(data["stems"]),
        list(data["compound_patterns"]),
        list(data["compound_weights"]),
    )


def _load_suffix_weights() -> dict[str, int]:
    data = json.loads(SUFFIX_WEIGHTS_PATH.read_text(encoding="utf-8"))
    return dict(data["weights"])


try:
    STEMS, COMPOUND_PATTERNS, COMPOUND_WEIGHTS = _load_stems()
    SUFFIX_WEIGHTS = _load_suffix_weights()
except (FileNotFoundError, OSError):
    STEMS = []
    COMPOUND_PATTERNS = []
    COMPOUND_WEIGHTS = []
    SUFFIX_WEIGHTS = {}


# Single-word stems are used inside compound patterns ({a} {b}, {a} & {b},
# {a}-{b}) so that two multi-word stems can never combine with a three-word
# suffix and push word count past the 2-6 envelope.
_SINGLE_WORD_STEMS = [s for s in STEMS if " " not in s]


class OrgPatternedGenerator:
    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str:
        rng = ctx.rng
        pattern = rng.choices(
            COMPOUND_PATTERNS, weights=COMPOUND_WEIGHTS, k=1
        )[0]
        if "{b}" in pattern:
            a = rng.choice(_SINGLE_WORD_STEMS)
            b = rng.choice(_SINGLE_WORD_STEMS)
            while b == a:
                b = rng.choice(_SINGLE_WORD_STEMS)
            base = pattern.format(a=a, b=b)
        else:
            base = pattern.format(a=rng.choice(STEMS))

        suffix = rng.choices(
            list(SUFFIX_WEIGHTS.keys()),
            weights=list(SUFFIX_WEIGHTS.values()),
            k=1,
        )[0]
        result = f"{base} {suffix}"

        if original and original == original.upper():
            return result.upper()
        return result


def try_load() -> OrgPatternedGenerator | None:
    """Return a generator if data files are present; else None.

    STEMS_PATH is read at call time so tests can ``monkeypatch.setattr``
    it to a missing path and exercise the fallback-to-legacy_faker
    branch of the registry.
    """
    if not STEMS_PATH.is_file() or not SUFFIX_WEIGHTS_PATH.is_file():
        return None
    return OrgPatternedGenerator()
