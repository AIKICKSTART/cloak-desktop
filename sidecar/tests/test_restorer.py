from collections.abc import AsyncIterator

import pytest

from app.services.restorer import Restorer, restore_stream

MAP = {
    "{{PERSON_1}}": "John Smith",
    "{{ADDRESS_1}}": "14 Smith Street, Sydney NSW 2000",
    "{{ACCOUNT_1}}": "1234-5678-9012-3456",
}

# Synthetic-value map — mirrors what the user-facing LLM actually echoes
# after being shown session.synthesized_text.
SYNTH_MAP = {
    "James Nguyen": "John Smith",
    "42 Collins Street, Melbourne VIC 3000": "14 Smith Street, Sydney NSW 2000",
    "9988-0011-2233-4455": "1234-5678-9012-3456",
}


def test_restorer_substitutes_complete_placeholder_in_single_chunk() -> None:
    r = Restorer(MAP)
    out = r.feed("Hello {{PERSON_1}}.")
    out += r.flush()
    assert out == "Hello John Smith."


def test_restorer_defers_partial_placeholder_until_complete() -> None:
    r = Restorer(MAP)
    a = r.feed("Hello {{PERS")
    b = r.feed("ON_1}}, welcome.")
    c = r.flush()
    assert a + b + c == "Hello John Smith, welcome."
    assert "{{" not in (a + b + c)


def test_restorer_handles_every_byte_split_in_placeholder() -> None:
    """Force-split between every adjacent pair of bytes; all variants must restore."""
    text = "A: {{PERSON_1}} B: {{ADDRESS_1}} C: {{ACCOUNT_1}} D."
    expected = (
        f"A: {MAP['{{PERSON_1}}']} "
        f"B: {MAP['{{ADDRESS_1}}']} "
        f"C: {MAP['{{ACCOUNT_1}}']} D."
    )
    for split in range(1, len(text)):
        r = Restorer(MAP)
        out = r.feed(text[:split]) + r.feed(text[split:]) + r.flush()
        assert out == expected, f"failed at split {split}: got {out!r}"


def test_restorer_unknown_placeholder_passes_through() -> None:
    r = Restorer(MAP)
    out = r.feed("Mystery: {{PERSON_99}}.") + r.flush()
    assert out == "Mystery: {{PERSON_99}}."


def test_restorer_many_small_chunks() -> None:
    text = "Dear {{PERSON_1}}, account {{ACCOUNT_1}} is active."
    r = Restorer(MAP)
    out = "".join(r.feed(c) for c in text) + r.flush()
    assert out == f"Dear {MAP['{{PERSON_1}}']}, account {MAP['{{ACCOUNT_1}}']} is active."


@pytest.mark.asyncio
async def test_restore_stream_end_to_end() -> None:
    async def gen() -> AsyncIterator[str]:
        for piece in ["Dear {{PER", "SON_1}}, ", "your ", "account ", "{{ACCOUNT_1}}."]:
            yield piece

    chunks: list[str] = []
    async for c in restore_stream(gen(), MAP):
        chunks.append(c)
    assert "".join(chunks) == f"Dear {MAP['{{PERSON_1}}']}, your account {MAP['{{ACCOUNT_1}}']}."


# -------- Synthetic-value restoration --------


def test_restorer_substitutes_synthetic_in_single_chunk() -> None:
    r = Restorer(synthetic_to_value=SYNTH_MAP)
    out = r.feed("James Nguyen lives at 42 Collins Street, Melbourne VIC 3000.")
    out += r.flush()
    assert "James Nguyen" not in out
    assert "42 Collins Street" not in out
    assert out == "John Smith lives at 14 Smith Street, Sydney NSW 2000."


def test_restorer_handles_synthetic_split_across_chunks() -> None:
    r = Restorer(synthetic_to_value=SYNTH_MAP)
    # "James Nguyen" split mid-name, possibly at every byte.
    full = "Hi James Nguyen, your account 9988-0011-2233-4455."
    expected = "Hi John Smith, your account 1234-5678-9012-3456."
    # Feed one char at a time to exercise the buffer-holdback logic.
    pieces: list[str] = []
    for ch in full:
        pieces.append(r.feed(ch))
    pieces.append(r.flush())
    assert "".join(pieces) == expected


def test_restorer_longest_first_beats_substring() -> None:
    # If both "James" → "X" and "James Nguyen" → "Y" are in the map,
    # the longer key must win so we don't corrupt the longer match.
    r = Restorer(synthetic_to_value={
        "James": "DO_NOT_PICK_ME",
        "James Nguyen": "John Smith",
    })
    out = r.feed("James Nguyen") + r.flush()
    assert out == "John Smith"


def test_restorer_combines_placeholder_and_synthetic() -> None:
    # Sometimes models echo the placeholder and sometimes the synth —
    # both paths should land on the original.
    r = Restorer(
        placeholder_to_value={"{{PERSON_1}}": "John Smith"},
        synthetic_to_value={"James Nguyen": "John Smith"},
    )
    out = r.feed("The placeholder was {{PERSON_1}} but the model echoed James Nguyen.")
    out += r.flush()
    assert out == "The placeholder was John Smith but the model echoed John Smith."


@pytest.mark.asyncio
async def test_restore_stream_synthetic_end_to_end() -> None:
    async def gen() -> AsyncIterator[str]:
        for piece in ["Hi Ja", "mes ", "Nguyen, please contact 9988-", "0011-2233-4455."]:
            yield piece

    chunks: list[str] = []
    async for c in restore_stream(gen(), synthetic_to_value=SYNTH_MAP):
        chunks.append(c)
    assert "".join(chunks) == (
        "Hi John Smith, please contact 1234-5678-9012-3456."
    )


# ---------------------------------------------------------------------------
# Unicode dash tolerance — MiniMax-M2.7 (and many markdown renderers) emit
# U+2011 non-breaking hyphens in technical IDs. The restorer must fold every
# Unicode dash variant to ASCII ``-`` before substring match, otherwise
# synthetic IDs never restore and leak into the chat panel.
# ---------------------------------------------------------------------------

ID_SYNTH_MAP = {
    "UPI-TYR-59105": "EMP-LWS-01129",
    "FBS-UZ-50977-2104": "LWS-HR-00704-2026",
}


def test_restorer_folds_u2011_non_breaking_hyphen() -> None:
    """MiniMax's default dash in IDs — confirmed against a real stream."""
    r = Restorer(synthetic_to_value=ID_SYNTH_MAP)
    # U+2011 is the non-breaking hyphen the model actually emits.
    out = r.feed("manager UPI\u2011TYR\u201159105 signed off.")
    out += r.flush()
    assert out == "manager EMP-LWS-01129 signed off."


@pytest.mark.parametrize("dash_char,codename", [
    ("\u2010", "hyphen"),
    ("\u2011", "non-breaking hyphen"),
    ("\u2012", "figure dash"),
    ("\u2013", "en-dash"),
    ("\u2014", "em-dash"),
    ("\u2015", "horizontal bar"),
    ("\u2212", "minus sign"),
    ("-", "ascii hyphen"),
])
def test_restorer_folds_every_dash_variant(dash_char: str, codename: str) -> None:
    r = Restorer(synthetic_to_value=ID_SYNTH_MAP)
    # Build the synthetic id with the exotic dash the model might emit.
    fancy_id = f"UPI{dash_char}TYR{dash_char}59105"
    out = r.feed(f"id={fancy_id} done.")
    out += r.flush()
    assert out == "id=EMP-LWS-01129 done.", (
        f"dash {codename!r} ({dash_char!r}) didn't fold"
    )


def test_restorer_leaves_non_dash_unicode_alone() -> None:
    """Emoji, accented chars, fullwidth — all pass through untouched."""
    r = Restorer(synthetic_to_value=ID_SYNTH_MAP)
    out = r.feed("café 🎉 FULLWIDTH Ａ then UPI\u2011TYR\u201159105.")
    out += r.flush()
    assert out == "café 🎉 FULLWIDTH Ａ then EMP-LWS-01129."


def test_restorer_handles_chunk_split_across_fancy_dash() -> None:
    """Chunk boundary falls inside the ID; the holdback must carry the
    partial match forward until the whole synthetic key lands."""
    r = Restorer(synthetic_to_value=ID_SYNTH_MAP)
    chunks: list[str] = []
    # Split deliberately on and around the U+2011 chars.
    for piece in ["Reference: UPI", "\u2011TYR", "\u201159105 signed off."]:
        emitted = r.feed(piece)
        if emitted:
            chunks.append(emitted)
    chunks.append(r.flush())
    assert "".join(chunks) == "Reference: EMP-LWS-01129 signed off."
