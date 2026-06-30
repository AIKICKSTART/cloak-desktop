from app.services.pdf_extract import _collapse_letter_spacing


def test_collapses_multi_token_heading() -> None:
    out = _collapse_letter_spacing("CO R E CAPA BI LITI ES")
    assert "CO R E" not in out
    # Collapsed form is CORECAPABILITIES (one word, acknowledged limitation).
    assert "CORE" in out


def test_preserves_letter_spaced_person_names() -> None:
    # Single-letter tokens only — must NOT collapse so SPACED_PERSON matches.
    assert _collapse_letter_spacing("N I C O L E F L E U R E N") == "N I C O L E F L E U R E N"


def test_ignores_normal_addresses() -> None:
    assert _collapse_letter_spacing("15 James St, Sydney NSW 2000") == "15 James St, Sydney NSW 2000"


def test_ignores_normal_all_caps_short_words() -> None:
    assert _collapse_letter_spacing("ALL CAPS SHORT WORDS HERE") == "ALL CAPS SHORT WORDS HERE"


def test_ignores_plain_paragraph() -> None:
    txt = "This is a normal paragraph with multiple words in it."
    assert _collapse_letter_spacing(txt) == txt
