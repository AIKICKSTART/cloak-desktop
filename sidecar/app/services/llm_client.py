"""User-facing chat providers behind one Protocol.

This is the ONE module permitted to import ``openai``.

Providers:
  * :class:`OpenRouterChatClient` — OpenRouter. Used for the **user-facing
    chat** (reasoning on the synthesised document). Defaults to
    ``minimax/minimax-m2.5:free`` but the user can switch at request time.
  * :class:`PiProxyChatClient` — local ``pi-openai-proxy``. Alternative
    user-chat provider when the user wants to reason via pi-hosted models.

Both call the OpenAI-compatible endpoint on their respective hosts by
overriding ``base_url``.

Defence-in-depth: every outbound prompt is re-scanned with Presidio. Any PII
detected raises :class:`TrustBoundaryViolation` before the HTTP call is made.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass
from typing import Any, Protocol

from openai import AsyncOpenAI

from app.config import pi_proxy_auth_token, settings
from app.services.audit import log_trust_boundary_violation
from app.services.detector import contains_pii, detect

# Minimum characters a forbidden value must have before we literal-match
# it against an outbound prompt. Shorter tokens ("No", "AU", "Dr") trigger
# false positives all over ordinary English text — and they aren't
# meaningful PII anyway. This floor protects against the demo docs'
# form-field values (Yes/No checkboxes, state codes) that the detector
# occasionally rolls into ``session.replacements``.
_FORBIDDEN_MIN_LEN = 4

SYSTEM_PROMPT = (
    "You are analysing a document whose sensitive entities have already been "
    "swapped for realistic-but-synthetic stand-ins (names, addresses, phone "
    "numbers, account numbers, identifiers, dates). Treat every proper noun, "
    "identifier, and number in the document as ground truth — reason over it "
    "as you would a real document.\n"
    "\n"
    "DOCUMENT WORK RULES — you may create protected artifacts and edit the "
    "live Synthesized preview with tools (Excel cells/formulas/rows, "
    "analysis sheets, charts, filters, conditional formatting, Word "
    "sections/review packs, PDF annotations/stamps, Excel models, reports, "
    "emails, and exports), "
    "but every tool must operate on the synthetic document view only. Never "
    "request, infer, or use raw original values. Restoration happens locally "
    "after the response when the user asks to reveal originals.\n"
    "\n"
    "VERBATIM-ECHO RULES — the post-processor performs deterministic "
    "substring matching on these tokens to restore the real values before "
    "the user reads your answer. If you paraphrase or alter them, the swap "
    "fails and the user sees the synthetic values instead of the originals.\n"
    "\n"
    "  1. When you mention any name, identifier, address, phone number, "
    "     email, account number, or date from the document, copy it "
    "     VERBATIM — character-for-character — from the document text. "
    "     No rewording, no abbreviation, no pronouns replacing the full "
    "     form, no case / punctuation / diacritic normalisation.\n"
    "  2. Use ASCII hyphens (``-``) only. Never substitute en-dash (–), "
    "     em-dash (—), non-breaking hyphen, or figure dash inside IDs.\n"
    "  3. Never invent values that are not in the document.\n"
    "  4. If you see a token shaped like ``{{TYPE_N}}`` (e.g. "
    "     ``{{PERSON_1}}``), preserve it verbatim.\n"
    "\n"
    "FORMATTING RULES — the answer is rendered with premium editorial "
    "typography (react-markdown + GFM). Use markdown structure to make the "
    "response scannable:\n"
    "\n"
    "  • Open with a one-sentence lede — no heading.\n"
    "  • Use ``##`` headings for distinct sections (e.g. People, Dates, "
    "    Outstanding items). Do NOT use ``#`` level-1 headings.\n"
    "  • Use ``- `` bullet lists for enumerations; ``1.`` numbered lists "
    "    when order or priority matters.\n"
    "  • Use a GFM table whenever the answer is inherently tabular "
    "    (component / amount, date / event, name / role).\n"
    "  • Use ``**bold**`` to highlight names, identifiers, amounts, and "
    "    dates the reader should not miss.\n"
    "  • Use inline code ``like-this`` only for machine identifiers "
    "    (e.g. ``ADBE-04471``, ``{{PERSON_1}}``). Not for regular names.\n"
    "  • Use ``>`` blockquotes for direct excerpts from the document.\n"
    "  • Be concise — prefer short sentences and precise nouns."
)


@dataclass(frozen=True)
class TextDelta:
    content: str


@dataclass(frozen=True)
class ToolCallDelta:
    """Incremental tool-call piece from a streaming chat completion.

    Providers stream tool-call arguments as a JSON string built up
    chunk-by-chunk; ``index`` lets the consumer reassemble multi-call
    streams. ``id`` and ``name`` arrive on the first delta of each call.
    """

    index: int
    id: str | None
    name: str | None
    arguments: str | None


@dataclass(frozen=True)
class StreamStop:
    finish_reason: str | None


StreamEvent = TextDelta | ToolCallDelta | StreamStop


class TrustBoundaryViolation(RuntimeError):
    """Raised when an outbound prompt contains PII that should never reach the LLM."""


class InferenceFailed(RuntimeError):
    """Raised when the remote model call fails for a non-trust reason."""


class ChatClient(Protocol):
    """Minimal surface we depend on — makes the whole service mockable in tests.

    ``stream`` is an async generator (a regular callable that returns
    ``AsyncIterator[str]`` directly), not a coroutine.
    """

    def stream(self, user_prompt: str) -> AsyncIterator[str]: ...

    async def complete(self, user_prompt: str, *, system_prompt: str | None = None) -> str: ...


def _enforce_trust_boundary(
    prompt: str,
    *,
    forbidden_values: Collection[str] | None = None,
    session_id: str = "unknown",
) -> None:
    """Fail closed when the outbound prompt leaks real PII.

    ``forbidden_values`` is the authoritative signal — the exact raw
    originals from the session's replacement map. A literal substring
    match means an original leaked past the synthesizer; raise.

    When no list is supplied (synthesis paths that haven't tracked
    originals yet, or ad-hoc callers) we fall back to the Presidio-based
    heuristic — noisier, but better than nothing. Note: synthesised
    document text is *expected* to trigger Presidio (fake names look
    real), so callers that hand us synthesised text MUST pass
    ``forbidden_values`` to avoid false-positive blocks.

    An EMPTY list also falls through to the Presidio heuristic (S13):
    the list is empty precisely when detection found nothing to swap —
    the case where a detector false-negative is most dangerous — so the
    backstop must not silently no-op there.

    Every positive detection writes a ``trust_boundary_violation`` event
    to the burn log BEFORE raising — so attempted leaks remain auditable
    even though the transmission is aborted.
    """
    if forbidden_values:
        leaks: list[str] = []
        for v in forbidden_values:
            if not v or len(v) < _FORBIDDEN_MIN_LEN:
                continue
            # Word-boundary match when the value is purely word chars;
            # fall back to literal substring for values with punctuation
            # (emails, SSNs, phone numbers — already distinctive enough).
            if re.fullmatch(r"\w+", v):
                if re.search(rf"\b{re.escape(v)}\b", prompt):
                    leaks.append(v)
            elif v in prompt:
                leaks.append(v)
        if leaks:
            # Log entity types derived from the map, not the leaked
            # values themselves — never write raw PII to the audit log.
            log_trust_boundary_violation(
                session_id=session_id,
                entity_types=["forbidden_value"] * len(leaks),
                count=len(leaks),
            )
            raise TrustBoundaryViolation(
                "Original PII leaked into outbound prompt. "
                f"Transmission blocked. count={len(leaks)}"
            )
        return
    if contains_pii(prompt):
        leaked_types = [d.entity_type for d in detect(prompt)]
        log_trust_boundary_violation(
            session_id=session_id,
            entity_types=leaked_types,
            count=len(leaked_types),
        )
        raise TrustBoundaryViolation(
            f"PII detected in outbound LLM prompt (types={sorted(set(leaked_types))}). "
            "Transmission blocked."
        )


def enforce_trust_boundary_messages(
    messages: list[dict[str, Any]],
    *,
    forbidden_values: Collection[str] | None = None,
    session_id: str = "unknown",
) -> None:
    """Re-scan every string message content before it leaves a tool-capable
    client.

    Defence-in-depth for the ``stream_with_tools`` paths. The /ask gate runs
    once on the user prompt, but the tool loop appends turns and re-dispatches
    the whole ``messages`` list each iteration — and the CLI backend renders
    that entire list into one subprocess prompt. Re-scanning here closes the
    gap at the actual egress point.

    ``forbidden_values`` MUST be supplied: synthesised document text is
    expected to trip the Presidio fallback (fake names look real), so without
    the authoritative originals list this would false-positive block.
    """
    for message in messages:
        content = message.get("content")
        if isinstance(content, str) and content:
            _enforce_trust_boundary(
                content,
                forbidden_values=forbidden_values,
                session_id=session_id,
            )


def build_user_prompt(transformed_text: str, question: str) -> str:
    """Compose the user message that will be sent remotely."""
    return (
        "Document (sensitive values have been placeholder-substituted):\n"
        f'"""\n{transformed_text.strip()}\n"""\n\n'
        f"Question: {question.strip()}\n\n"
        "Answer using the placeholders where the question references entities."
    )


class OpenRouterChatClient:
    """User-facing chat model via OpenRouter (OpenAI-compatible endpoint).

    Per-request model override is supported so the UI can let the user pick.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        self._default_model = model or settings.openrouter_model
        self._openai = AsyncOpenAI(
            api_key=api_key or settings.openrouter_api_key,
            base_url=base_url or settings.openrouter_base_url,
            default_headers={
                "HTTP-Referer": "http://localhost:3000",
                "X-Title": "Cloak Replace for Acrobat",
            },
        )

    async def stream(
        self,
        user_prompt: str,
        *,
        model: str | None = None,
        forbidden_values: Collection[str] | None = None,
        system_prompt: str | None = None,
    ) -> AsyncIterator[str]:
        _enforce_trust_boundary(user_prompt, forbidden_values=forbidden_values)
        try:
            response = await self._openai.chat.completions.create(
                model=model or self._default_model,
                messages=[
                    {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                stream=True,
                temperature=0.3,
            )
        except Exception as exc:
            raise InferenceFailed(str(exc)) from exc
        async for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content

    async def complete(
        self,
        user_prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
    ) -> str:
        _enforce_trust_boundary(user_prompt)
        try:
            response = await self._openai.chat.completions.create(
                model=model or self._default_model,
                messages=[
                    {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                stream=False,
                temperature=0.3,
            )
        except Exception as exc:
            raise InferenceFailed(str(exc)) from exc
        if not response.choices:
            raise InferenceFailed("Empty completion from OpenRouter")
        content = response.choices[0].message.content
        if not content:
            raise InferenceFailed("Empty content in completion")
        return content

    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        tools: list[dict[str, Any]],
        forbidden_values: Collection[str] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        # Trust boundary: the tool loop re-dispatches the full message list
        # each turn. Re-scan before egress to the remote OpenRouter endpoint,
        # matching the CLI and pi-proxy backends.
        enforce_trust_boundary_messages(messages, forbidden_values=forbidden_values)
        async for ev in _stream_tools_via_openai(
            self._openai,
            messages,
            model=model or self._default_model,
            tools=tools,
        ):
            yield ev


class PiProxyChatClient:
    """Chat via the local ``pi-openai-proxy`` (OpenAI-compatible HTTP).

    Same stream shape as :class:`OpenRouterChatClient` — only the
    ``base_url`` and the auth-token handling differ.
    """

    def __init__(self) -> None:
        self._openai = AsyncOpenAI(
            api_key=pi_proxy_auth_token() or "noauth",
            base_url=settings.pi_proxy_url,
        )

    async def stream(
        self,
        user_prompt: str,
        *,
        model: str,
        forbidden_values: Collection[str] | None = None,
        system_prompt: str | None = None,
    ) -> AsyncIterator[str]:
        _enforce_trust_boundary(user_prompt, forbidden_values=forbidden_values)
        try:
            response = await self._openai.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                stream=True,
                temperature=0.3,
            )
        except Exception as exc:
            raise InferenceFailed(f"pi proxy request failed: {exc}") from exc
        async for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content

    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        tools: list[dict[str, Any]],
    ) -> AsyncIterator[StreamEvent]:
        async for ev in _stream_tools_via_openai(
            self._openai,
            messages,
            model=model,
            tools=tools,
        ):
            yield ev


async def _stream_tools_via_openai(
    client: AsyncOpenAI,
    messages: list[dict[str, Any]],
    *,
    model: str,
    tools: list[dict[str, Any]],
) -> AsyncIterator[StreamEvent]:
    """Shared OpenAI tool-streaming loop. Yields TextDelta / ToolCallDelta /
    StreamStop. Trust-boundary enforcement happens at the caller — by the
    time we get here the messages have already been gated."""
    try:
        response = await client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            stream=True,
            temperature=0.3,
        )
    except Exception as exc:
        raise InferenceFailed(str(exc)) from exc
    async for chunk in response:
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        delta = choice.delta
        if delta and delta.content:
            yield TextDelta(content=delta.content)
        if delta and getattr(delta, "tool_calls", None):
            for tc in delta.tool_calls:
                fn = getattr(tc, "function", None)
                yield ToolCallDelta(
                    index=getattr(tc, "index", 0) or 0,
                    id=getattr(tc, "id", None),
                    name=getattr(fn, "name", None) if fn else None,
                    arguments=getattr(fn, "arguments", None) if fn else None,
                )
        if choice.finish_reason:
            yield StreamStop(finish_reason=choice.finish_reason)


# Module-level chat client. Tests inject their own instances.
chat_client: OpenRouterChatClient | None = (
    OpenRouterChatClient() if settings.openrouter_api_key else None
)
