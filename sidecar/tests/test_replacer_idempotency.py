from app.services.replacer import replace_session
from app.session import Segment, Session


def _make_session() -> Session:
    session = Session(document_id="doc_idem", filename="t.pdf", pdf_bytes=b"")
    session.segments = [
        Segment(
            segment_id="seg_1",
            type="paragraph",
            text="John Smith filed a claim. John Smith also paid.",
        ),
    ]
    return session


def test_replace_session_idempotent_on_repeat_call() -> None:
    session = _make_session()
    reps1, text1 = replace_session(session)
    reps2, text2 = replace_session(session)
    assert text1 == text2
    assert len(reps1) == len(reps2)
    # No duplication of placeholder entries.
    assert len({r.placeholder for r in reps2}) == len(reps2)
