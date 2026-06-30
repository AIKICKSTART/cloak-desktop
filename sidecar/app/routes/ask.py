from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.services import agent_tools
from app.services import llm_client as llm
from app.services.cli_chat import CliChatClient, cli_available
from app.services.cli_chat import find_cli_model
from app.services.audit import log_chat_event
from app.services.pi_chat import PiChatClient, pi_available
from app.services.pi_chat import find_model as find_pi_model
from app.services.replacer import mask_originals, placeholder_to_value_map
from app.services.restorer import Restorer
from app.services.skill_router import (
    pick_skill_for_session,
    skill_prompt_for_session,
)
from app.session import store

logger = logging.getLogger(__name__)

router = APIRouter()

# Hard ceiling on the tool-call → continue loop. The model could keep
# emitting tool calls indefinitely; cap at 5 per /ask request to bound
# latency and prevent runaway authoring sprees.
_MAX_TOOL_TURNS = 5


class AskRequest(BaseModel):
    documentId: str
    question: str
    # Per-request model id from the curated pi dropdown — e.g.
    # "MiniMax-M2.7-highspeed", "kimi-for-coding". See
    # ``pi_chat.AVAILABLE_MODELS`` for the authoritative list. If the
    # pi-openai-proxy is unreachable and no OpenRouter fallback is
    # configured, the endpoint returns ``CHAT_OFFLINE`` in-band.
    model: str | None = None


@router.post("/ask")
async def ask_endpoint(body: AskRequest) -> EventSourceResponse:  # noqa: PLR0915
    # NOTE: we intentionally DO NOT raise HTTP errors before the stream
    # opens. EventSource on the browser side treats a non-200 status as
    # "Failed to fetch" with no error detail. Instead, always open the
    # stream with 200 and emit any error as an SSE event the UI can show.
    session = store.get(body.documentId)
    missing_session = session is None
    missing_replace = session is not None and not session.transformed_text
    chat_blocked = session is not None and not session.chat_allowed

    forbidden_values: list[str] = []
    if session is not None and not missing_replace:
        document_text = session.synthesized_text or session.transformed_text
        document_text = mask_originals(document_text, session)
        question = mask_originals(body.question, session)
        prompt = llm.build_user_prompt(document_text, question)
        restorer = Restorer(
            placeholder_to_value=placeholder_to_value_map(session),
        )
        forbidden_values = [
            r.original for r in session.replacements if r.original and r.policy == "swap"
        ]
    else:
        prompt = ""
        restorer = Restorer()

    selected_model = body.model or "unknown"
    cli_model = find_cli_model(selected_model)
    use_cli = cli_model is not None and cli_available(cli_model.provider)
    use_pi = not use_cli and pi_available() and find_pi_model(selected_model) is not None
    missing_client = not use_cli and not use_pi and llm.chat_client is None

    skill_system_prompt: str | None = None
    skill_name: str | None = None
    if session is not None and not missing_replace:
        skill_name = pick_skill_for_session(session)
        skill_prefix = skill_prompt_for_session(session)
        if skill_prefix:
            skill_system_prompt = f"{skill_prefix}\n\n{llm.SYSTEM_PROMPT}"

    if session is not None and not missing_replace:
        log_chat_event(
            session_id=session.document_id,
            model=selected_model,
            question_chars=len(body.question),
        )

    async def events() -> AsyncIterator[dict[str, str]]:
        if missing_session:
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "SESSION_EXPIRED",
                            "message": (
                                f"Session {body.documentId} not found — likely "
                                "expired after a sidecar restart. Hard-refresh "
                                "the page and relaunch the demo."
                            ),
                        },
                    }
                )
            }
            return
        if missing_replace:
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "REPLACEMENT_FAILED",
                            "message": (
                                "Document not yet processed — wait for the redaction "
                                "pipeline to finish."
                            ),
                        },
                    }
                )
            }
            return
        if chat_blocked:
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "CHAT_DEMO_ONLY",
                            "message": (
                                "Chat is locked to trusted Cloak demo sessions or the "
                                "local desktop app. Upload processing remains local, "
                                "but model calls are blocked for this session."
                            ),
                        },
                    }
                )
            }
            return
        if missing_client:
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "CHAT_OFFLINE",
                            "message": (
                                "Chat backend is offline — the pi-openai-proxy is not "
                                "reachable on "
                                f"{settings.pi_proxy_url}. Start it with "
                                "``bash scripts/pi-proxy.sh`` (dev) or "
                                "``sudo systemctl start cloak-pi-proxy`` (VPS)."
                            ),
                        },
                    }
                )
            }
            return

        yield {
            "data": json.dumps(
                {
                    "status": "starting",
                    "backend": "cli" if use_cli else "pi" if use_pi else "openrouter",
                    "model": selected_model,
                    "skill": skill_name,
                }
            )
        }

        # Outbound trust-boundary gate runs once on the user prompt now;
        # the tool-use loop only ever appends `role:tool` results we
        # generated locally, so there's no further raw PII exposure.
        try:
            llm._enforce_trust_boundary(
                prompt,
                forbidden_values=forbidden_values,
                session_id=body.documentId,
            )
        except llm.TrustBoundaryViolation as exc:
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "TRUST_BOUNDARY_VIOLATION",
                            "message": str(exc),
                        },
                    }
                )
            }
            return

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": skill_system_prompt or llm.SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        try:
            async for ev in _drive_tool_loop(
                use_cli=use_cli,
                use_pi=use_pi,
                selected_model=selected_model,
                messages=messages,
                document_id=body.documentId,
                forbidden_values=forbidden_values,
                restorer=restorer,
            ):
                yield ev
        except llm.TrustBoundaryViolation as exc:
            yield {
                "data": json.dumps(
                    {
                        "error": {"code": "TRUST_BOUNDARY_VIOLATION", "message": str(exc)},
                    }
                )
            }
        except llm.InferenceFailed as exc:
            yield {
                "data": json.dumps(
                    {
                        "error": {"code": "INFERENCE_FAILED", "message": str(exc)},
                    }
                )
            }
        except (RuntimeError, ValueError, OSError) as exc:
            yield {
                "data": json.dumps(
                    {
                        "error": {"code": "INFERENCE_FAILED", "message": str(exc)},
                    }
                )
            }
        except Exception as exc:  # noqa: BLE001 — final safety net
            yield {
                "data": json.dumps(
                    {
                        "error": {
                            "code": "INFERENCE_FAILED",
                            "message": f"{type(exc).__name__}: {exc}",
                        },
                    }
                )
            }

    return EventSourceResponse(events())


async def _drive_tool_loop(  # noqa: PLR0912, PLR0913
    *,
    use_cli: bool,
    use_pi: bool,
    selected_model: str,
    messages: list[dict[str, Any]],
    document_id: str,
    forbidden_values: list[str],
    restorer: Restorer,
) -> AsyncIterator[dict[str, str]]:
    """One model call → maybe execute tools → loop. Yields SSE events.

    The model may emit text + tool_calls in the same turn. Text is
    streamed through the Restorer immediately. Tool calls are buffered
    until the turn ends (finish_reason="tool_calls"); then we execute
    them server-side, append the assistant turn + tool results to the
    message history, and loop for the model's follow-up.
    """
    for turn in range(_MAX_TOOL_TURNS):
        text_buf = ""
        tool_calls: dict[int, _PartialToolCall] = {}
        finish_reason: str | None = None

        if use_cli:
            client = CliChatClient()
            stream = client.stream_with_tools(
                messages,
                model_id=selected_model,
                tools=agent_tools.TOOLS,
                forbidden_values=forbidden_values,
            )
        elif use_pi:
            client = PiChatClient()
            stream = client.stream_with_tools(
                messages,
                model_id=selected_model,
                tools=agent_tools.TOOLS,
                forbidden_values=forbidden_values,
            )
        else:
            assert llm.chat_client is not None
            stream = llm.chat_client.stream_with_tools(
                messages,
                model=selected_model,
                tools=agent_tools.TOOLS,
                forbidden_values=forbidden_values,
            )

        async for ev in stream:
            if isinstance(ev, llm.TextDelta):
                text_buf += ev.content
                restored = restorer.feed(ev.content)
                if restored:
                    yield {"data": json.dumps({"delta": restored})}
            elif isinstance(ev, llm.ToolCallDelta):
                slot = tool_calls.setdefault(ev.index, _PartialToolCall())
                slot.update(ev)
            elif isinstance(ev, llm.StreamStop):
                finish_reason = ev.finish_reason

        if not tool_calls:
            tail = restorer.flush()
            if tail:
                yield {"data": json.dumps({"delta": tail})}
            yield {"data": json.dumps({"done": True})}
            return

        # Some models (and the pi proxy) don't emit a finish_reason for
        # OpenAI-format tool calls; treat the presence of tool_calls as
        # the trigger regardless.
        logger.info(
            "ask: tool turn=%d finish=%s text_chars=%d tool_calls=%d",
            turn,
            finish_reason,
            len(text_buf),
            len(tool_calls),
        )

        # Append assistant message reflecting what the model emitted.
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": text_buf or None,
            "tool_calls": [
                {
                    "id": tc.id or f"call_{idx}",
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments or "{}"},
                }
                for idx, tc in sorted(tool_calls.items())
            ],
        }
        messages.append(assistant_msg)

        # Execute every tool call and append its result.
        for idx, partial in sorted(tool_calls.items()):
            call_id = partial.id or f"call_{idx}"
            name = partial.name or ""
            yield {
                "data": json.dumps(
                    {
                        "tool_use_started": {
                            "id": call_id,
                            "name": name,
                        },
                    }
                )
            }
            try:
                args = agent_tools.parse_arguments(partial.arguments)
                result = agent_tools.run_tool(
                    name=name,
                    arguments=args,
                    document_id=document_id,
                    forbidden_values=forbidden_values,
                )
                tool_payload = {
                    "ok": True,
                    "filename": result.filename,
                    "mime_type": result.mime_type,
                    "size": result.size,
                    "summary": result.summary,
                }
                yield {
                    "data": json.dumps(
                        {
                            "tool_use_completed": {
                                "id": call_id,
                                "name": name,
                                "filename": result.filename,
                                "mime_type": result.mime_type,
                                "size": result.size,
                            },
                        }
                    )
                }
            except (agent_tools.ToolExecutionError, llm.TrustBoundaryViolation) as exc:
                tool_payload = {"ok": False, "error": str(exc)}
                yield {
                    "data": json.dumps(
                        {
                            "tool_use_failed": {"id": call_id, "name": name, "error": str(exc)},
                        }
                    )
                }
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": json.dumps(tool_payload),
                }
            )
        # Loop: the model now sees the tool result and writes the user-facing
        # confirmation. Continue until a turn returns no tool calls.

    # Hit ceiling — flush whatever's buffered and bail with an explicit done.
    tail = restorer.flush()
    if tail:
        yield {"data": json.dumps({"delta": tail})}
    yield {
        "data": json.dumps(
            {
                "delta": (
                    f"\n\n_(stopped after {_MAX_TOOL_TURNS} tool turns — refusing to "
                    "loop further)_\n"
                ),
            }
        )
    }
    yield {"data": json.dumps({"done": True})}


class _PartialToolCall:
    """Mutable accumulator for a streaming tool call."""

    __slots__ = ("id", "name", "arguments")

    def __init__(self) -> None:
        self.id: str | None = None
        self.name: str | None = None
        self.arguments: str = ""

    def update(self, delta: llm.ToolCallDelta) -> None:
        if delta.id and not self.id:
            self.id = delta.id
        if delta.name and not self.name:
            self.name = delta.name
        if delta.arguments:
            self.arguments += delta.arguments
