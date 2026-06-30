"""G-NAF-backed AU address generator.

Composes addresses by pairing a **synthetic** street lexeme (drawn
from ``data/org_stems.json`` and asserted not-in-index) with a
**real** suburb-state-postcode triple from the G-NAF index. Real
locality semantics stay; deliverability doesn't — the composed
address cannot resolve to a real resident because the street name
is not one G-NAF knows about.

The street_names table remains in the schema as a *rejection index*
(membership test to reject synthetic stems that happen to collide
with a real street) rather than a source to draw from.

Expected schema::

    CREATE TABLE street_names (
        name TEXT NOT NULL,
        street_types TEXT NOT NULL  -- JSON array of type names (unused
                                    -- at runtime; retained for the
                                    -- build script's upstream shape)
    );
    CREATE TABLE suburb_postcode (
        suburb TEXT NOT NULL,
        state TEXT NOT NULL,
        postcode TEXT NOT NULL
    );

The operator script :mod:`sidecar.scripts.build_gnaf_index` ingests
the Geoscape G-NAF CSV dump into this shape.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from app.services.entity_generators import Generator, GeneratorContext


# Weighted AU street-type distribution (approximation of G-NAF national
# shares — Street/Road dominate, long-tail tapers). Used for composing
# synthetic lexemes; not drawn from the index.
_STREET_TYPES: list[tuple[str, int]] = [
    ("Street", 32),
    ("Road", 22),
    ("Avenue", 12),
    ("Drive", 10),
    ("Lane", 8),
    ("Crescent", 6),
    ("Court", 5),
    ("Place", 3),
    ("Parade", 2),
]
_STREET_TYPE_NAMES = [t for t, _ in _STREET_TYPES]
_STREET_TYPE_WEIGHTS = [w for _, w in _STREET_TYPES]

_MAX_STEM_RETRIES = 8

# Reuse the curated AU-flavour stem bank from the org generator — same
# shape (single-token proper noun) and already committed. Loaded lazily
# so tests that monkeypatch paths still see the current bank.
_STEM_SOURCE = (
    Path(__file__).resolve().parents[3] / "data" / "org_stems.json"
)
_STEMS: list[str] | None = None


def _stems() -> list[str]:
    """Single-token curated stems — real AU streets are typically one
    word (e.g., 'Kingsford Street', not 'Meridian Point Street'), so
    multi-token stems from the org bank are filtered out."""
    global _STEMS
    if _STEMS is None:
        payload = json.loads(_STEM_SOURCE.read_text(encoding="utf-8"))
        raw = payload.get("stems", payload) if isinstance(payload, dict) else payload
        _STEMS = [s for s in raw if isinstance(s, str) and s and " " not in s]
    return _STEMS


class GnafAddressGenerator:
    """Callable address generator bound to a SQLite index file."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._real_street_names: set[str] | None = None
        self._triples: list[tuple[str, str, str]] | None = None

    def _load(self) -> None:
        if self._real_street_names is not None and self._triples is not None:
            return
        triples: list[tuple[str, str, str]] = []
        with sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True) as conn:
            real = {
                name for (name,) in conn.execute("SELECT name FROM street_names")
            }
            for suburb, state, postcode in conn.execute(
                "SELECT suburb, state, postcode FROM suburb_postcode"
            ):
                triples.append((suburb, state, postcode))
        self._real_street_names = real
        self._triples = triples

    def _synthetic_stem(self, ctx: GeneratorContext) -> str:
        """Draw from the curated stem bank, rejecting any stem that
        matches a real G-NAF street name. On exhaustion, prefix the
        last candidate with ``New`` so it cannot collide by construction."""
        assert self._real_street_names is not None
        stems = _stems()
        stem = ""
        for _ in range(_MAX_STEM_RETRIES):
            stem = ctx.rng.choice(stems)
            if stem not in self._real_street_names:
                return stem
        return f"New{stem}"

    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext
    ) -> str:
        self._load()
        assert self._triples is not None
        rng = ctx.rng
        stem = self._synthetic_stem(ctx)
        street_type = rng.choices(
            _STREET_TYPE_NAMES, weights=_STREET_TYPE_WEIGHTS, k=1
        )[0]
        suburb, state, postcode = rng.choice(self._triples)
        house_no = rng.randint(1, 999)
        unit_prefix = f"{rng.randint(1, 50)}/" if rng.random() < 0.3 else ""
        return (
            f"{unit_prefix}{house_no} {stem} {street_type}, "
            f"{suburb} {state} {postcode}"
        )


def try_load(env_var: str = "GNAF_INDEX_PATH") -> Generator | None:
    """Return a bound generator if the env var points at a real SQLite,
    else ``None`` so the registry falls back to legacy_faker."""
    path = os.getenv(env_var)
    if not path:
        return None
    db = Path(path)
    if not db.is_file():
        return None
    return GnafAddressGenerator(db)
