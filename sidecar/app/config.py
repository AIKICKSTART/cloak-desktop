from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Env file resolution order (later entries win on conflict per pydantic-settings):
    #   1. Repo-root ``.env``     — developer default.
    #   2. ``sidecar/.env``       — what the deploy workflow writes on the VPS.
    # Production secrets therefore override dev defaults without the dev needing
    # to delete their local ``.env``.
    model_config = SettingsConfigDict(
        env_file=[
            Path(__file__).parent.parent.parent / ".env",
            Path(__file__).parent.parent / ".env",
        ],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Nemotron (NVIDIA NIM) — used for synthesis of placeholder replacements.
    nvidia_api_key: str | None = Field(default=None, alias="NVIDIA_API_KEY")
    nvidia_base_url: str = Field("https://integrate.api.nvidia.com/v1", alias="NVIDIA_BASE_URL")
    nvidia_model: str = Field("nvidia/llama-3.1-nemotron-ultra-253b-v1", alias="NVIDIA_MODEL")

    # OpenRouter — user-facing chat model (reasons on the synthesised document).
    openrouter_api_key: str | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field("https://openrouter.ai/api/v1", alias="OPENROUTER_BASE_URL")
    openrouter_model: str = Field("minimax/minimax-m2.5:free", alias="OPENROUTER_MODEL")

    # Adobe PDF Services — optional Export PDF Form Data integration.
    # Sign up at https://developer.adobe.com/document-services/ to obtain
    # client_id / client_secret. Leave unset to use local pypdf AcroForm only.
    adobe_client_id: str | None = Field(default=None, alias="PDF_SERVICES_CLIENT_ID")
    adobe_client_secret: str | None = Field(default=None, alias="PDF_SERVICES_CLIENT_SECRET")

    sidecar_host: str = Field("127.0.0.1", alias="SIDECAR_HOST")
    sidecar_port: int = Field(8000, alias="SIDECAR_PORT")
    sidecar_cors_origin: str = Field("http://localhost:3000", alias="SIDECAR_CORS_ORIGIN")
    local_api_token: str | None = Field(default=None, alias="CLOAK_LOCAL_API_TOKEN")

    # Fail-closed auth (S1): when CLOAK_LOCAL_API_TOKEN is unset the sidecar
    # only serves /api/* on a loopback bind. Setting this flag is the ONLY
    # supported way to intentionally run unauthenticated on a non-loopback
    # host (not recommended outside isolated test rigs).
    allow_unauthenticated: bool = Field(default=False, alias="CLOAK_ALLOW_UNAUTHENTICATED")

    # L2.5 — GLiNER PII model (urchade/gliner_multi_pii-v1).
    enable_gliner_detector: bool = Field(True, alias="ENABLE_GLINER_DETECTOR")

    # pi-openai-proxy — OpenAI-compatible HTTP wrapper around the pi CLI.
    # Launch with ``npm i -g @victor-software-house/pi-openai-proxy``
    # then ``pi-openai-proxy`` (defaults to 127.0.0.1:4141). The sidecar
    # health-probes this URL at startup to decide whether to expose pi
    # models in /api/models.
    pi_proxy_url: str = Field("http://localhost:4141/v1", alias="PI_PROXY_URL")
    pi_proxy_auth_token: str | None = Field(default=None, alias="PI_PROXY_AUTH_TOKEN")
    pi_proxy_auth_token_file: Path | None = Field(default=None, alias="PI_PROXY_AUTH_TOKEN_FILE")

    # Public demo chat gate. Uploads can still run local processing, but
    # remote model chat is enabled only for trusted demo launches or local
    # desktop API calls that already passed the sidecar bearer token.
    trusted_demo_token: str | None = Field(default=None, alias="CLOAK_TRUSTED_DEMO_TOKEN")

    # Where uploaded PDF bytes are spilled to disk. Sessions keep metadata
    # in-memory but the raw PDF (up to 25 MB each) lives on disk so a
    # burst of uploads can't push the sidecar past its 4 GB systemd
    # memory cap. Directory is created on startup if missing.
    upload_dir: Path = Field(
        default=Path(__file__).parent.parent / "var" / "uploads",
        alias="CLOAK_UPLOAD_DIR",
    )

    # AUDIT-03 — at-rest encryption for the burn-protocol JSONL.
    # Fernet-compatible key: 32 url-safe base64 bytes. Unset → plaintext
    # (dev default). When set, every append is AES-128-CBC + HMAC-SHA256
    # encrypted before disk write; reads detect encryption and decrypt.
    # Plaintext and encrypted lines co-exist so files written before the
    # key was provisioned remain readable.
    audit_encryption_key: str | None = Field(default=None, alias="AUDIT_ENCRYPTION_KEY")


settings = Settings()

# Hosts that count as "this machine" — for the SIDECAR_HOST bind check and
# for request.client.host peer checks on management/trusted endpoints.
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})

# Origins of the packaged desktop webview (Tauri/WebView2) and the local
# dev/preview servers. Single source of truth shared by the CORS allowlist
# (app.main) and the token-less upload chat gate (app.routes.upload).
NATIVE_LOCAL_ORIGINS: tuple[str, ...] = (
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
    "http://127.0.0.1:4174",
    "http://localhost:4174",
    "http://127.0.0.1:5174",
    "http://localhost:5174",
)


def pi_proxy_auth_token() -> str | None:
    """Return the token required by the local pi-openai-proxy, if configured."""
    if settings.pi_proxy_auth_token:
        return settings.pi_proxy_auth_token

    token_file = (
        settings.pi_proxy_auth_token_file
        or Path(__file__).resolve().parents[2] / ".pi-agent" / "proxy-token.txt"
    )
    try:
        token = token_file.read_text(encoding="utf-8").lstrip("\ufeff").strip()
    except OSError:
        return None
    return token or None
