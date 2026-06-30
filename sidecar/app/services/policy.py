"""Two-policy token map: SWAP vs RETAIN.

The guarantee Cloak makes is that the redacted-and-replaced version of a
document produces the SAME analytical answer as the original. That only
holds if calculation-critical values (amounts, percentages, counts) reach
the external LLM unchanged. Identifiers are swappable — arithmetic is not.

SWAP — phi_mapper generates a format-preserving synthetic replacement.
RETAIN — detected for audit visibility but passed through unchanged to the
         LLM. The ledger surfaces these with a distinct badge.
"""

from __future__ import annotations

from typing import Literal

Policy = Literal["swap", "retain"]

# Identifiers — safely substitutable because the LLM's answer under
# substitution is semantically equivalent.
SWAP_TYPES: frozenset[str] = frozenset(
    {
        "person",
        "email",
        "phone",
        "address",
        "ssn",
        "tax_id",
        "account",
        "organization",
        "identifier",
        "health_id",
        "business_id",
        "date",
        "date_of_birth",
        # Demo-surface custom types that reduce to identifier shape:
        "vehicle",
        "claim_id",
        "matter_id",
        "employee_id",
        "medical_id",
    }
)

# Calc-critical values — must reach the LLM unchanged so arithmetic and
# aggregation produce the same answer as on the original document.
RETAIN_TYPES: frozenset[str] = frozenset(
    {
        "currency_amount",
        "percentage",
        "count",
        "duration",
        "measurement",
    }
)


def policy_for(entity_type: str) -> Policy:
    """Return the policy for a detected entity type.

    Types not explicitly listed default to ``"swap"`` so any future detector
    adding an identifier-shape type is treated safely by default.
    """
    if entity_type in RETAIN_TYPES:
        return "retain"
    return "swap"
