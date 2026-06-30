"""Same-answer property: calc-critical values must reach the LLM unchanged.

If currency amounts or percentages get swapped with synthetic values, the
external model reasons on fabricated numbers and its answer won't match
what a run on the unredacted document would give. The policy split keeps
identifiers SWAPped and calc-critical values RETAINed.
"""

from __future__ import annotations

from app.services.phi_mapper import phi_map_session
from app.services.policy import RETAIN_TYPES, SWAP_TYPES, policy_for
from app.services.replacer import replace_session
from app.session import Segment, Session


def _session_from_text(text: str) -> Session:
    s = Session(document_id="doc_calc", filename="loan.pdf", pdf_bytes=b"")
    s.segments = [Segment(segment_id="seg_1", type="paragraph", text=text)]
    return s


# -------- policy_for helper --------


def test_policy_for_currency_is_retain() -> None:
    assert policy_for("currency_amount") == "retain"


def test_policy_for_percentage_is_retain() -> None:
    assert policy_for("percentage") == "retain"


def test_policy_for_person_is_swap() -> None:
    assert policy_for("person") == "swap"


def test_policy_for_unknown_defaults_swap() -> None:
    assert policy_for("some_new_type_we_havent_defined") == "swap"


def test_swap_and_retain_types_dont_overlap() -> None:
    assert SWAP_TYPES.isdisjoint(RETAIN_TYPES)


# -------- pipeline end-to-end --------


def test_currency_passes_through_unchanged() -> None:
    text = (
        "Loan application from John Smith. "
        "Requested amount $38,000 at 5.25% APR over 36 months. "
        "Contact: john.smith@example.com."
    )
    s = _session_from_text(text)
    replace_session(s)

    # Literal calc values must remain in the transformed text.
    assert "$38,000" in s.transformed_text
    assert "5.25%" in s.transformed_text

    # Identifier-type values must NOT be in the transformed text.
    assert "John Smith" not in s.transformed_text
    assert "john.smith@example.com" not in s.transformed_text


def test_phi_map_preserves_retain_values() -> None:
    text = "Premium $1,482.50 p.a. at 4.9% APR. Customer Jane Doe."
    s = _session_from_text(text)
    replace_session(s)
    phi_map_session(s)

    # After synthesis the calc values must STILL be unchanged.
    assert "$1,482.50" in s.synthesized_text
    assert "4.9%" in s.synthesized_text
    # Identifier got synthesised.
    assert "Jane Doe" not in s.synthesized_text


def test_ledger_has_both_policies_present() -> None:
    text = (
        "Client: Jane Doe (jane@example.com). "
        "Retainer $5,000 at 6.5% APR."
    )
    s = _session_from_text(text)
    replace_session(s)

    policies = {r.policy for r in s.replacements}
    assert "swap" in policies
    assert "retain" in policies


def test_retain_replacement_placeholder_equals_original() -> None:
    text = "Invoice total $2,400.00 due 2026-05-01."
    s = _session_from_text(text)
    replace_session(s)

    retained = [r for r in s.replacements if r.policy == "retain"]
    assert retained, "expected at least one retained replacement"
    for r in retained:
        # For RETAIN rows, placeholder == original so the ledger UI can show
        # the value unchanged with a distinct policy badge.
        assert r.placeholder == r.original


def test_retain_is_idempotent_on_repeated_values() -> None:
    text = "Premium $1,482.50. Excess $500. Paid $1,482.50 last year."
    s = _session_from_text(text)
    replace_session(s)

    retained_values = [r.original for r in s.replacements if r.policy == "retain"]
    # "$1,482.50" occurs twice in the source but should be recorded once.
    assert retained_values.count("$1,482.50") == 1
