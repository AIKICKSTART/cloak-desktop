"""Streaming restoration over LLM tokens.

The LLM sees the synthesized document (fake-but-plausible values like
"James Nguyen") rather than raw PII or ``{{TYPE_N}}`` placeholders. Its
streamed answer therefore echoes those synthetic values. We swap them
back to the originals on the client's trust-boundary side before the
user reads the answer.

Two substitution kinds are applied in parallel:

  1. ``{{TYPE_N}}`` placeholders the model may have echoed anyway
     (some LLMs copy them verbatim on certain prompts).
  2. Synthetic values (arbitrary strings — "James Nguyen", phone
     numbers, full addresses) mapped back to originals via
     :func:`app.services.phi_mapper.reverse_lookup`.

Streaming correctness:
  LLM tokens can split either kind of match across chunk boundaries.
  We buffer up to the length of the longest substitutable key minus
  one, then emit everything before that point. The buffer is
  bounded by ``max_key_len`` regardless of stream length.

AC-9 / AC-10.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

_PLACEHOLDER_PATTERN = re.compile(r"\{\{[A-Z_]+_\d+\}\}")

# Unicode dash codepoints that LLMs (notably MiniMax via MiniMax-M2.7) emit
# in place of ASCII ``-`` when rendering technical identifiers. Folding
# these to ASCII at both map-build and buffer-append time is what lets
# ``"UPI‑TYR‑59105"`` (U+2011) match the stored key ``"UPI-TYR-59105"``
# (U+002D). The fold is idempotent and a no-op for ASCII-only text.
_DASH_FOLD = str.maketrans({
    "\u2010": "-",  # hyphen
    "\u2011": "-",  # non-breaking hyphen ← MiniMax's default in IDs
    "\u2012": "-",  # figure dash
    "\u2013": "-",  # en-dash
    "\u2014": "-",  # em-dash
    "\u2015": "-",  # horizontal bar
    "\u2212": "-",  # minus sign
})


def _fold_dashes(s: str) -> str:
    """Collapse every Unicode dash variant to ASCII ``-``."""
    return s.translate(_DASH_FOLD)


class Restorer:
    """Stateful restorer. Feed ``feed(chunk)`` → get restored chunks.

    ``placeholder_to_value`` — ``{{TYPE_N}}`` → original.
    ``synthetic_to_value`` — fake-realistic value → original (e.g.
    ``"James Nguyen"`` → ``"John Smith"``).

    If only one of the maps is supplied, the other is treated as empty.
    """

    def __init__(
        self,
        placeholder_to_value: dict[str, str] | None = None,
        synthetic_to_value: dict[str, str] | None = None,
    ) -> None:
        self._placeholder_map = placeholder_to_value or {}
        # Longest-first ordering so a synthetic full name beats its
        # first-name substring. Drop empty keys so the scanner never
        # fires on "". Fold Unicode dashes in the key so match is robust
        # against whatever dash char the model echoes — the buffer gets
        # folded to match, see ``feed()``.
        items = [
            (_fold_dashes(k), v)
            for k, v in (synthetic_to_value or {}).items()
            if k and v and k != v
        ]
        items.sort(key=lambda kv: -len(kv[0]))
        self._synth_items = items
        self._max_synth_len = max((len(k) for k, _ in items), default=0)
        self._buffer = ""
        logger.info(
            "restorer: synth_items=%d max_synth_len=%d placeholders=%d",
            len(self._synth_items), self._max_synth_len,
            len(self._placeholder_map),
        )

    def feed(self, chunk: str) -> str:
        # Fold Unicode dashes before matching so MiniMax-style
        # non-breaking hyphens still hit the ASCII-keyed synthetic map.
        self._buffer += _fold_dashes(chunk)
        return self._drain(final=False)

    def flush(self) -> str:
        out = self._drain(final=True)
        # Diagnostic only fires in DEBUG — a non-empty residue here means
        # some synthetic string survived the drain (chunk boundary edge
        # case, map miss, etc.). The user's chat-panel still emits ``out``
        # verbatim; this just surfaces where restoration gaps are.
        if logger.isEnabledFor(logging.DEBUG):
            leaked = [
                synth for synth, _ in self._synth_items if synth in out
            ]
            if leaked:
                logger.debug("restorer: flush residue contains %s", leaked[:5])
        return out

    # ----- internals -----

    def _drain(self, *, final: bool) -> str:
        # 1. Placeholder regex pass (cheap and catches any leaked tokens).
        if self._placeholder_map:
            self._buffer = _PLACEHOLDER_PATTERN.sub(
                self._substitute_placeholder, self._buffer,
            )

        # 2. Synthetic-value pass — literal string replacement,
        # longest-first so multi-word names win over substrings.
        if self._synth_items:
            for synth, original in self._synth_items:
                if synth in self._buffer:
                    self._buffer = self._buffer.replace(synth, original)

        if final:
            out, self._buffer = self._buffer, ""
            return out

        safe_end = self._safe_emit_index()
        out = self._buffer[:safe_end]
        self._buffer = self._buffer[safe_end:]
        return out

    def _substitute_placeholder(self, match: re.Match[str]) -> str:
        placeholder = match.group(0)
        return self._placeholder_map.get(placeholder, placeholder)

    def _safe_emit_index(self) -> int:
        """Hold back the tail whenever it could still be the start of a
        substitutable match — a placeholder or any synthetic value.

        For placeholders: watch for a lone ``{`` or an unclosed ``{{``.
        For synthetic values: hold the last ``max_synth_len - 1`` chars.
        """
        buf = self._buffer
        hold = 0
        # Placeholder lookbehind
        last_open = buf.rfind("{{")
        if last_open != -1 and "}}" not in buf[last_open + 2 :]:
            hold = max(hold, len(buf) - last_open)
        elif buf.endswith("{"):
            hold = max(hold, 1)
        # Synthetic-value lookbehind — hold last (max_len - 1) chars so
        # the next chunk can complete any in-flight match.
        if self._max_synth_len > 1:
            hold = max(hold, self._max_synth_len - 1)
        return max(0, len(buf) - hold)


async def restore_stream(
    tokens: AsyncIterator[str],
    placeholder_to_value: dict[str, str] | None = None,
    synthetic_to_value: dict[str, str] | None = None,
) -> AsyncIterator[str]:
    restorer = Restorer(placeholder_to_value, synthetic_to_value)
    async for chunk in tokens:
        out = restorer.feed(chunk)
        if out:
            yield out
    tail = restorer.flush()
    if tail:
        yield tail
