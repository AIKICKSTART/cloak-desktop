from app.services.confidence_scorer import score_session
from app.services.phi_mapper import phi_map_session
from app.session import Replacement, Session


def _base_session() -> Session:
    s = Session(document_id="doc_scs", filename="t.pdf", pdf_bytes=b"")
    s.transformed_text = "Hi {{PERSON_1}}, your email is {{EMAIL_1}}."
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
    ]
    return s


def test_score_empty_session_is_perfect() -> None:
    s = Session(document_id="doc_empty", filename="t.pdf", pdf_bytes=b"")
    score = score_session(s)
    assert score.score == 1.0
    assert score.entities_total == 0


def test_score_after_phi_map_is_perfect() -> None:
    s = _base_session()
    phi_map_session(s)
    score = score_session(s)
    assert score.score == 1.0
    assert score.entity_coverage == 1.0
    assert score.structural_integrity == 1.0
    assert score.airlock_pass == 1.0
    assert score.originals_leaked == 0
    assert score.placeholders_remaining == 0


def test_score_detects_leftover_placeholder() -> None:
    s = _base_session()
    phi_map_session(s)
    # Simulate incomplete substitution.
    s.synthesized_text = s.synthesized_text + " and {{PERSON_2}} also"
    score = score_session(s)
    assert score.structural_integrity == 0.0
    assert score.placeholders_remaining == 1
    assert score.score < 1.0


def test_score_detects_original_leak() -> None:
    s = _base_session()
    phi_map_session(s)
    # Simulate an original slipping into the synthesised text.
    s.synthesized_text = s.synthesized_text + " Signed, John Smith."
    score = score_session(s)
    assert score.airlock_pass == 0.0
    assert score.originals_leaked >= 1
    assert score.score < 1.0


def test_score_detects_missing_synthetic() -> None:
    s = _base_session()
    phi_map_session(s)
    # Drop one synthetic mapping.
    s.placeholder_to_synthetic.pop("{{PERSON_1}}")
    score = score_session(s)
    assert score.entity_coverage == 0.5
    assert score.entities_missing_synthetic == 1


def test_score_type_preservation_catches_malformed_email() -> None:
    s = _base_session()
    phi_map_session(s)
    # Corrupt the email synthetic so it no longer matches email shape.
    s.placeholder_to_synthetic["{{EMAIL_1}}"] = "not-an-email"
    s.synthesized_text = s.transformed_text.replace(
        "{{EMAIL_1}}", "not-an-email"
    ).replace("{{PERSON_1}}", s.placeholder_to_synthetic["{{PERSON_1}}"])
    score = score_session(s)
    assert score.type_preservation < 1.0
