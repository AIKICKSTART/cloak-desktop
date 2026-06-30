"""BSB-directory-backed account generator (Phase 5).

Shape-aware:
  * A 16-digit original (credit-card-style) gets a 16-digit dashed
    twin — preserves shape for downstream placement / visual spacing.
  * Everything else gets ``NNN-NNN NNNNNNNN`` — real BSB drawn from
    the committed AusPayNet public directory, paired with a random
    8-digit account number.

The BSB half is a real public bank/branch identifier — non-identifying
on its own — and the account number is random, so no recombination
can echo a real account identity.

Determinism: ``ctx.rng`` is HMAC-seeded per ``(session, original)`` by
``phi_mapper.generate_synthetic`` so the twin is stable.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.services.entity_generators import GeneratorContext

_DATA_DIR = Path(__file__).resolve().parents[3] / "data"
DIRECTORY_PATH = _DATA_DIR / "bsb_directory.json"


def _load_directory() -> dict[str, dict[str, str]]:
    data = json.loads(DIRECTORY_PATH.read_text(encoding="utf-8"))
    return dict(data["entries"])


try:
    DIRECTORY: dict[str, dict[str, str]] = _load_directory()
except (FileNotFoundError, OSError):
    DIRECTORY = {}


_BSB_CODES = list(DIRECTORY.keys())


def _is_credit_card_shape(original: str) -> bool:
    digits = "".join(c for c in original if c.isdigit())
    return len(digits) == 16


class AccountBsbGenerator:
    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str:
        rng = ctx.rng
        if _is_credit_card_shape(original):
            groups = [
                "".join(str(rng.randint(0, 9)) for _ in range(4))
                for _ in range(4)
            ]
            return "-".join(groups)
        bsb = rng.choice(_BSB_CODES)
        account = "".join(str(rng.randint(0, 9)) for _ in range(8))
        return f"{bsb} {account}"


def try_load() -> AccountBsbGenerator | None:
    """Return a generator if the committed directory is present; else None."""
    if not DIRECTORY_PATH.is_file():
        return None
    return AccountBsbGenerator()
