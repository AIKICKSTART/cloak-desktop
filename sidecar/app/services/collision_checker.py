"""Uniqueness gate between generator output and session state.

A synthetic twin is only ever acceptable if (a) it does not equal the
original value and (b) it is not already the twin of a *different*
original in the same session. The second rule prevents the restorer
from silently mapping a remote-LLM answer back to the wrong person
when two different originals happen to share a twin.

The dispatcher in :mod:`phi_mapper` loops up to :data:`MAX_RETRIES`
times with a bumped HMAC salt on each attempt; if none clears the
gate, :class:`CollisionRetriesExhausted` is raised.
"""

from __future__ import annotations

from app.session import Session

MAX_RETRIES = 5


class CollisionRetriesExhausted(RuntimeError):
    """All re-rolls produced a synthetic that collided with the session."""


def unique_for_session(
    synthetic: str, original: str, session: Session
) -> bool:
    # Rect-only marks (drawn by the user without a selected text layer)
    # have no original to protect — let whatever the generator emitted
    # through unchallenged rather than uselessly burning retries.
    if not original:
        return True
    if synthetic == original:
        return False
    for existing in session.placeholder_to_synthetic.values():
        if existing == synthetic:
            return False
    return True
