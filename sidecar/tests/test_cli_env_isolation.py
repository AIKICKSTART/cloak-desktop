"""S3 — CLI chat backends must not inherit the sidecar's secret
environment or run inside the sidecar working tree.

The spawned codex/claude CLIs are full agentic coding tools fed
attacker-influenceable document text; a copied ``os.environ`` would hand
them every sidecar secret (OpenRouter/MiniMax keys, the vault master
key) and a ``Path.cwd()`` working dir would expose ``.env`` files and
``var/uploads`` raw originals.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.services import cli_chat

_SECRET_VARS = [
    "OPENROUTER_API_KEY",
    "MINIMAX_API_KEY",
    "NVIDIA_API_KEY",
    "PI_PROXY_AUTH_TOKEN",
    "AUDIT_ENCRYPTION_KEY",
    "SECURITY_VAULT_MASTER_KEY",
    "VAULT_MASTER_KEY",
    "CLOAK_LOCAL_API_TOKEN",
    "CLOAK_TRUSTED_DEMO_TOKEN",
]


def test_cli_env_strips_sidecar_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _SECRET_VARS:
        monkeypatch.setenv(name, "sekret-value")
    for provider in (None, "codex", "claude"):
        env = cli_chat._cli_env(provider)
        for name in _SECRET_VARS:
            assert name not in env, f"{name} leaked into {provider!r} CLI env"
        assert "PATH" in env


def test_cli_env_passes_only_own_provider_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "codex-auth")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-auth")

    codex_env = cli_chat._cli_env("codex")
    assert codex_env.get("OPENAI_API_KEY") == "codex-auth"
    assert "ANTHROPIC_API_KEY" not in codex_env

    claude_env = cli_chat._cli_env("claude")
    assert claude_env.get("ANTHROPIC_API_KEY") == "claude-auth"
    assert "OPENAI_API_KEY" not in claude_env

    base_env = cli_chat._cli_env()
    assert "OPENAI_API_KEY" not in base_env
    assert "ANTHROPIC_API_KEY" not in base_env


def test_isolated_cwd_is_outside_the_sidecar_tree() -> None:
    cwd = cli_chat._isolated_cwd()
    assert cwd.exists()
    sidecar_root = Path(__file__).resolve().parent.parent
    assert sidecar_root not in [cwd, *cwd.parents], (
        "CLI agent cwd must not live under the sidecar tree"
    )
    assert cwd not in sidecar_root.parents, (
        "CLI agent cwd must not be an ancestor of the sidecar tree"
    )


@pytest.mark.asyncio
async def test_communicate_spawns_with_minimal_env_and_isolated_cwd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end: a real child process must see neither the sidecar's
    secrets nor the sidecar's working directory."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sekret-value")
    monkeypatch.setenv("SECURITY_VAULT_MASTER_KEY", "sekret-value")
    script = (
        "import json, os, sys;"
        "sys.stdout.write(json.dumps({'cwd': os.getcwd(),"
        " 'env': sorted(os.environ)}))"
    )
    out = await cli_chat._communicate(
        [sys.executable, "-c", script], "", timeout=60, provider="codex",
    )
    payload = json.loads(out)
    assert "OPENROUTER_API_KEY" not in payload["env"]
    assert "SECURITY_VAULT_MASTER_KEY" not in payload["env"]
    assert Path(payload["cwd"]).resolve() == cli_chat._isolated_cwd().resolve()


@pytest.mark.asyncio
async def test_run_codex_points_cd_at_isolated_dir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    async def fake_communicate(args, stdin_text, *, timeout, provider):
        captured["args"] = args
        captured["provider"] = provider
        out = Path(args[args.index("--output-last-message") + 1])
        out.write_text("answer", encoding="utf-8")
        return ""

    monkeypatch.setattr(cli_chat, "_which", lambda command: "codex")
    monkeypatch.setattr(cli_chat, "_communicate", fake_communicate)

    text = await cli_chat._run_codex("prompt", None)
    assert text == "answer"
    args = captured["args"]
    cd = Path(args[args.index("--cd") + 1])
    assert cd == cli_chat._isolated_cwd()
    assert cd != Path.cwd()
    assert captured["provider"] == "codex"
