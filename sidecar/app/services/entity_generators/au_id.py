"""Checksum-enforcing AU identifier generators (Phase 5, narrowed in
Phase 8, cross-checked in Phase 9).

PC-2 narrows the dispatch table to the two classes that have a
public authoritative register — ABN (business_id) and ACN — so a
downstream L1.5 checksum detector keeps flagging the twin.

Phase 9 closes the loop: a checksum-valid synthetic that happens to
match an identifier the ABR has ever issued must be re-rolled. The
compiled index at ``sidecar/data/abr_index.sqlite`` is a
membership-only store (ABN / ACN only, no entity names or addresses)
produced by :mod:`sidecar.scripts.build_abr_index`.

TFN (tax_id) and Medicare (health_id) are handled separately by
:mod:`mask_surrogate` because no public authoritative nonissuance
proof exists for either.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path
from random import Random
from typing import Callable

from app.services.checksum import (
    generate_valid_abn,
    generate_valid_acn,
)
from app.services.entity_generators import GeneratorContext

_log = logging.getLogger(__name__)


_REROLL_CAP = 5

_DISPATCH: dict[str, Callable[[Random], str]] = {
    "business_id": generate_valid_abn,
    "acn": generate_valid_acn,
}


class ABRRegister:
    """Read-only membership probe over the compiled ABR index.

    The SQLite at ``db_path`` is expected to expose ``registered_abns``
    (ABN TEXT PK) and ``registered_acns`` (ACN TEXT PK). Connections
    are opened lazily in read-only mode so instantiation is cheap and
    the register can be attached to a module-level generator without
    paying sqlite costs up-front.
    """

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            # Read-only connection — safe to share across FastAPI's thread pool
            # because sqlite3 read-only serialisation holds regardless of the
            # check_same_thread guard, and there are no writes to race on.
            self._conn = sqlite3.connect(
                f"file:{self._db_path}?mode=ro",
                uri=True,
                check_same_thread=False,
            )
        return self._conn

    def contains_abn(self, abn: str) -> bool:
        row = self._connect().execute(
            "SELECT 1 FROM registered_abns WHERE abn = ? LIMIT 1", (abn,)
        ).fetchone()
        return row is not None

    def contains_acn(self, acn: str) -> bool:
        row = self._connect().execute(
            "SELECT 1 FROM registered_acns WHERE acn = ? LIMIT 1", (acn,)
        ).fetchone()
        return row is not None


_PROBE_BY_TYPE: dict[str, Callable[[ABRRegister, str], bool]] = {
    "business_id": ABRRegister.contains_abn,
    "acn": ABRRegister.contains_acn,
}


class AuIdentifierGenerator:
    """Checksum-valid AU-identifier generator with optional ABR cross-check.

    When ``register`` is None, behaves exactly as in Phase 8 (pure
    checksum). When attached, every candidate is probed against the
    register and re-rolled on hit; the per-``(session, original)``
    rng flows through the retries so determinism is preserved.
    """

    def __init__(self, register: ABRRegister | None = None) -> None:
        self._register = register

    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str:
        gen = _DISPATCH.get(entity_type)
        if gen is None:
            raise KeyError(
                f"AuIdentifierGenerator: unsupported {entity_type!r}"
            )
        if self._register is None:
            return gen(ctx.rng)
        probe = _PROBE_BY_TYPE[entity_type]
        for _ in range(_REROLL_CAP):
            candidate = gen(ctx.rng)
            if not probe(self._register, candidate):
                return candidate
        raise RuntimeError(
            f"AuIdentifierGenerator: {_REROLL_CAP} re-rolls against ABR "
            f"register all hit (entity_type={entity_type!r})"
        )


def try_load(env_var: str = "ABR_INDEX_PATH") -> AuIdentifierGenerator:
    """Always returns a generator; attaches the ABR register when
    ``env_var`` points at a real SQLite file. No env var or a missing
    file degrades to Phase 8 behaviour (checksum-only)."""
    path = os.getenv(env_var)
    if path and Path(path).is_file():
        return AuIdentifierGenerator(register=ABRRegister(Path(path)))
    if path:
        # Env var is set but the file is missing — loud warning so an
        # operator who typos the path doesn't silently fall back to the
        # Phase 8 checksum-only path and think they have PC-2.
        _log.warning(
            "%s=%r set but file not found — falling back to checksum-only "
            "ABN/ACN generator (PC-2 register cross-check disabled)",
            env_var,
            path,
        )
    return AuIdentifierGenerator()
