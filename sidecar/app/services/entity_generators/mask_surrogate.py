"""Digit-mask surrogate for identifier classes with no nonissuance proof.

Phase 8 / PC-2. TFN and Medicare cannot be safely generated: neither
the ATO nor Services Australia publish an authoritative list of
unissued numbers, so any digit string that passes the checksum is a
candidate real identifier from an attacker's perspective. The
research-prescribed alternative is to emit a shape-preserving mask
that obviously cannot be a real number.

The mask preserves every non-digit character (spaces, hyphens,
slashes, parentheses) so the document still reads like a TFN / Medicare
line. Every digit becomes ``X``. Output is a pure function of the
original string — ``ctx.rng`` is accepted for registry-signature
compatibility but intentionally unused.
"""

from __future__ import annotations

from app.services.entity_generators import GeneratorContext


class MaskSurrogateGenerator:
    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str:
        return "".join("X" if c.isdigit() else c for c in original)


def try_load() -> MaskSurrogateGenerator:
    """Pure-stdlib, no data file — always available."""
    return MaskSurrogateGenerator()
