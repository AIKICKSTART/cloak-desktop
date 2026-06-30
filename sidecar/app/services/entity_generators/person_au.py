"""AEC/ABS-frequencies person generator (Phase 6).

Composes ``<given> <surname>`` by mechanical recombination from two
aggregate-frequency tables. Neither table contains any roll entry or
birth identifier — only counts. A given name drawn from the AEC
public-rolls aggregate is never paired with the real surname that
accompanied it on the roll, because no pairing is recorded.

Determinism: ``ctx.rng`` is HMAC-seeded per ``(session, original)`` by
``phi_mapper.generate_synthetic`` so a given ``(session, original)``
produces a stable twin. A generator-level retry guards against
accidentally echoing the original name even before the phi_mapper
collision gate fires.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.services.entity_generators import GeneratorContext

_DATA_DIR = Path(__file__).resolve().parents[3] / "data"
GIVEN_NAMES_PATH = _DATA_DIR / "aec_given_name_freq.json"
SURNAMES_PATH = _DATA_DIR / "au_surname_freq.json"


def _load_freq(path: Path) -> dict[str, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return dict(data["names"])


try:
    GIVEN_NAMES: dict[str, int] = _load_freq(GIVEN_NAMES_PATH)
    SURNAMES: dict[str, int] = _load_freq(SURNAMES_PATH)
except (FileNotFoundError, OSError):
    GIVEN_NAMES = {}
    SURNAMES = {}


_GIVEN_KEYS = list(GIVEN_NAMES.keys())
_GIVEN_WEIGHTS = list(GIVEN_NAMES.values())
_SURNAME_KEYS = list(SURNAMES.keys())
_SURNAME_WEIGHTS = list(SURNAMES.values())

_MAX_ECHO_RETRIES = 4


class PersonAuGenerator:
    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str:
        rng = ctx.rng
        original_norm = original.strip().lower()
        for _ in range(_MAX_ECHO_RETRIES + 1):
            given = rng.choices(_GIVEN_KEYS, weights=_GIVEN_WEIGHTS, k=1)[0]
            surname = rng.choices(
                _SURNAME_KEYS, weights=_SURNAME_WEIGHTS, k=1
            )[0]
            candidate = f"{given} {surname}"
            if candidate.lower() != original_norm:
                break
        # The retry loop almost never exits via exhaustion — the phi_mapper
        # collision checker re-rolls with a bumped salt in that case.

        if original and original == original.upper():
            return candidate.upper()
        return candidate


def try_load() -> PersonAuGenerator | None:
    """Return a generator only if both frequency files are present."""
    if not GIVEN_NAMES_PATH.is_file():
        return None
    if not SURNAMES_PATH.is_file():
        return None
    return PersonAuGenerator()
