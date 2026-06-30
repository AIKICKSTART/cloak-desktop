from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.llm_client import (
    InferenceFailed,
    StreamEvent,
    StreamStop,
    TextDelta,
    enforce_trust_boundary_messages,
)


@dataclass(frozen=True)
class CliModel:
    id: str
    label: str
    provider: str
    model: str | None


AVAILABLE_CLI_MODELS: list[CliModel] = [
    CliModel("codex-cli", "Codex CLI", "codex", None),
    CliModel("codex-gpt-5", "Codex CLI - GPT-5", "codex", "gpt-5"),
    CliModel("claude-sonnet", "Claude Code - Sonnet", "claude", "sonnet"),
    CliModel("claude-opus", "Claude Code - Opus", "claude", "opus"),
    CliModel("claude-haiku", "Claude Code - Haiku", "claude", "haiku"),
]


def list_cli_models() -> list[CliModel]:
    return [model for model in AVAILABLE_CLI_MODELS if cli_available(model.provider)]


def find_cli_model(model_id: str) -> CliModel | None:
    for model in AVAILABLE_CLI_MODELS:
        if model.id == model_id:
            return model
    return None


def cli_available(provider: str) -> bool:
    if provider == "codex":
        return _which("codex") is not None and _codex_authenticated()
    if provider == "claude":
        return _which("claude") is not None and _claude_authenticated()
    return False


class CliChatClient:
    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model_id: str,
        tools: list[dict[str, Any]],  # noqa: ARG002 - direct CLIs return text only for now.
        forbidden_values: Collection[str] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        model = find_cli_model(model_id)
        if model is None:
            raise ValueError(f"unknown CLI model_id: {model_id}")
        if not cli_available(model.provider):
            raise InferenceFailed(f"{model.provider} CLI is not installed or authenticated")

        # Trust boundary: this backend renders the full message list into one
        # subprocess prompt. Re-scan before any raw original can reach stdin.
        enforce_trust_boundary_messages(messages, forbidden_values=forbidden_values)
        prompt = _messages_to_prompt(messages)
        if model.provider == "codex":
            text = await _run_codex(prompt, model.model)
        else:
            text = await _run_claude(prompt, model.model)

        for chunk in _chunks(text):
            yield TextDelta(chunk)
        yield StreamStop("stop")


async def _run_codex(prompt: str, model: str | None) -> str:
    exe = _which("codex")
    if not exe:
        raise InferenceFailed("codex CLI not found")

    output_path = Path(tempfile.gettempdir()) / f"cloak-codex-{os.getpid()}.txt"
    output_path.unlink(missing_ok=True)

    args = [
        exe,
        "--ask-for-approval",
        "never",
        "exec",
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        "--ephemeral",
        "--cd",
        str(_isolated_cwd()),
        "--output-last-message",
        str(output_path),
        "--color",
        "never",
    ]
    if model:
        args.extend(["--model", model])
    args.append("-")

    await _communicate(args, prompt, timeout=240, provider="codex")
    try:
        text = output_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise InferenceFailed(f"codex CLI did not write an answer: {exc}") from exc
    finally:
        output_path.unlink(missing_ok=True)
    return text


async def _run_claude(prompt: str, model: str | None) -> str:
    exe = _which("claude")
    if not exe:
        raise InferenceFailed("claude CLI not found")
    args = [
        exe,
        "-p",
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "text",
    ]
    if model:
        args.extend(["--model", model])
    text = await _communicate(args, prompt, timeout=240, provider="claude")
    return text.strip()


async def _communicate(
    args: list[str], stdin_text: str, *, timeout: int, provider: str,
) -> str:
    creationflags = 0x08000000 if sys.platform.startswith("win") else 0
    process = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_cli_env(provider),
        cwd=str(_isolated_cwd()),
        creationflags=creationflags,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(stdin_text.encode("utf-8")),
            timeout=timeout,
        )
    except TimeoutError as exc:
        process.kill()
        await process.wait()
        raise InferenceFailed(f"{Path(args[0]).name} timed out") from exc

    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()
        if not detail:
            detail = stdout.decode("utf-8", errors="replace").strip()
        raise InferenceFailed(f"{Path(args[0]).name} failed: {detail[:800]}")
    return stdout.decode("utf-8", errors="replace")


def _messages_to_prompt(messages: list[dict[str, Any]]) -> str:
    rendered: list[str] = []
    for message in messages:
        role = str(message.get("role", "user")).upper()
        content = message.get("content")
        if content:
            rendered.append(f"{role}:\n{content}")
    rendered.append("ASSISTANT:")
    return "\n\n".join(rendered)


def _chunks(text: str, size: int = 220) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [""]


def _which(command: str) -> str | None:
    return shutil.which(command, path=_cli_env()["PATH"])


# Trust boundary (S3): the sidecar's own environment carries secrets
# (OPENROUTER/MINIMAX/NVIDIA keys, PI_PROXY_AUTH_TOKEN, the vault master
# key) and the spawned CLIs are full agentic coding tools whose prompt
# contains attacker-influenceable document text. Never hand them
# ``os.environ`` wholesale — allowlist the system vars they need to run
# plus ONLY that provider's own auth/config vars.
_BASE_ENV_VARS = (
    # Windows
    "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "PATHEXT",
    "TEMP", "TMP", "APPDATA", "LOCALAPPDATA",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME",
    # POSIX
    "HOME", "TMPDIR", "LANG", "LC_ALL", "USER", "SHELL", "TERM",
)

_PROVIDER_ENV_VARS: dict[str, tuple[str, ...]] = {
    "codex": ("OPENAI_API_KEY", "CODEX_HOME"),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR"),
}


def _isolated_cwd() -> Path:
    """Working directory for spawned CLI agents.

    An empty temp dir — never the sidecar root, which holds ``.env``
    files, ``.pi-agent/proxy-token.txt``, and the raw uploads under
    ``var/uploads`` that an agentic CLI must not be able to read.
    """
    path = Path(tempfile.gettempdir()) / "cloak-cli-agent"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cli_env(provider: str | None = None) -> dict[str, str]:
    allowed = _BASE_ENV_VARS + _PROVIDER_ENV_VARS.get(provider or "", ())
    env = {name: os.environ[name] for name in allowed if name in os.environ}
    extras = [
        Path.home() / "AppData" / "Roaming" / "npm",
        Path.home() / ".local" / "bin",
        Path.home() / "AppData" / "Local" / "OpenAI" / "Codex" / "bin",
    ]
    existing = os.environ.get("PATH", "")
    prefix = os.pathsep.join(str(path) for path in extras if path.exists())
    env["PATH"] = f"{prefix}{os.pathsep}{existing}" if prefix else existing
    return env


def _codex_authenticated() -> bool:
    exe = _which("codex")
    if not exe:
        return False
    try:
        result = _run_status([exe, "login", "status"], provider="codex")
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and "Logged in" in f"{result.stdout}\n{result.stderr}"


def _claude_authenticated() -> bool:
    exe = _which("claude")
    if not exe:
        return False
    try:
        result = _run_status([exe, "auth", "status"], provider="claude")
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and '"loggedIn": true' in result.stdout


def _run_status(args: list[str], *, provider: str):
    creationflags = 0x08000000 if sys.platform.startswith("win") else 0
    return subprocess.run(
        args,
        capture_output=True,
        check=False,
        creationflags=creationflags,
        cwd=str(_isolated_cwd()),
        env=_cli_env(provider),
        text=True,
        timeout=12,
    )
