import pytest

from app.services import phi_mapper
from app.services.collision_checker import CollisionRetriesExhausted
from app.services.phi_mapper import (
    generate_synthetic,
    phi_map_session,
    reverse_lookup,
)
from app.session import Replacement, Session


def _session(session_id: str = "doc_phi") -> Session:
    s = Session(document_id=session_id, filename="t.pdf", pdf_bytes=b"")
    s.transformed_text = (
        "Claimant: {{PERSON_1}}. Email {{EMAIL_1}}. Account {{ACCOUNT_1}}."
    )
    s.replacements = [
        Replacement(
            placeholder="{{PERSON_1}}",
            entity_type="person",
            original="John Smith",
            confidence=0.9,
            source="rule+model",
        ),
        Replacement(
            placeholder="{{EMAIL_1}}",
            entity_type="email",
            original="john@example.com",
            confidence=0.9,
            source="rule",
        ),
        Replacement(
            placeholder="{{ACCOUNT_1}}",
            entity_type="account",
            original="1234-5678-9012-3456",
            confidence=0.9,
            source="rule",
        ),
    ]
    return s


def test_generate_synthetic_is_deterministic_within_session() -> None:
    a = generate_synthetic("person", "John Smith", session_id="doc_A")
    b = generate_synthetic("person", "John Smith", session_id="doc_A")
    assert a == b


def test_generate_synthetic_differs_across_sessions() -> None:
    a = generate_synthetic("person", "John Smith", session_id="doc_A")
    b = generate_synthetic("person", "John Smith", session_id="doc_B")
    assert a != b, "same original in different sessions must map to different synthetics"


def test_generate_synthetic_preserves_format_for_account() -> None:
    synth = generate_synthetic("account", "1234-5678-9012-3456", session_id="doc_X")
    # 16 digits total, grouped 4-4-4-4 with hyphens.
    assert len(synth.replace("-", "")) == 16
    assert synth.count("-") == 3
    groups = synth.split("-")
    assert all(g.isdigit() and len(g) == 4 for g in groups)


def test_generate_synthetic_looks_like_an_email_for_email_type() -> None:
    synth = generate_synthetic("email", "john@example.com", session_id="doc_X")
    assert "@" in synth and "." in synth.split("@")[1]


def test_phi_map_session_populates_synthesized_text() -> None:
    s = _session()
    mapping = phi_map_session(s)
    assert set(mapping) == {"{{PERSON_1}}", "{{EMAIL_1}}", "{{ACCOUNT_1}}"}
    assert "{{PERSON_1}}" not in s.synthesized_text
    assert mapping["{{PERSON_1}}"] in s.synthesized_text


def test_phi_map_session_idempotent() -> None:
    s = _session()
    first = dict(phi_map_session(s))
    second = dict(phi_map_session(s))
    assert first == second


def test_phi_map_never_leaks_original_values() -> None:
    s = _session()
    phi_map_session(s)
    for rep in s.replacements:
        assert rep.original not in s.synthesized_text, (
            f"Original value leaked into synthesized text: {rep.original}"
        )


def test_reverse_lookup_round_trip() -> None:
    s = _session()
    phi_map_session(s)
    rev = reverse_lookup(s)
    for rep in s.replacements:
        synth = s.placeholder_to_synthetic[rep.placeholder]
        assert rev[synth] == rep.original


def test_phi_map_session_skips_collision_exhausted_replacement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One replacement that exhausts collision retries must not crash the
    rebuild — the unmark + re-synthesize flow has to remain robust against
    edge-case generators that can't synthesize a unique candidate.

    Trust boundary still holds: the placeholder is what reaches downstream,
    so a missing synthetic just leaves ``{{TYPE_N}}`` in the synthesized
    view rather than leaking the original.
    """
    s = _session()
    real_generate = phi_mapper.generate_synthetic

    def flaky(entity_type: str, original: str, **kwargs: object) -> str:
        if original == "1234-5678-9012-3456":
            raise CollisionRetriesExhausted(
                f"{entity_type!r} for {original!r} exhausted 5 retries"
            )
        return real_generate(entity_type, original, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(phi_mapper, "generate_synthetic", flaky)
    mapping = phi_map_session(s)

    assert "{{PERSON_1}}" in mapping
    assert "{{EMAIL_1}}" in mapping
    # The exhausted record gets no twin — placeholder is what survives.
    assert "{{ACCOUNT_1}}" not in mapping
    assert "{{ACCOUNT_1}}" in s.synthesized_text
