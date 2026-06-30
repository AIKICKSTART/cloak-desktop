# Cloak Sidecar

The trust boundary. Python FastAPI service that does all PII handling locally.

## Responsibilities

| Module | Purpose |
|---|---|
| `app/services/pdf_extract.py` | Extract text segments from an uploaded PDF |
| `app/services/detector.py` | Run Presidio to find PII entities |
| `app/services/replacer.py` | Generate `{{TYPE_N}}` placeholders with session-stable mapping |
| `app/services/restorer.py` | Stream LLM tokens through a boundary-safe placeholder → original substitution |
| `app/services/llm_client.py` | Call NVIDIA Nemotron 3 Ultra via OpenAI-compatible SDK |
| `app/routes/*.py` | FastAPI endpoints matching PRD §4.2 |
| `app/session.py` | In-memory session store |

## Run

```bash
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## Test

```bash
uv run pytest                       # everything
uv run pytest -k trust_boundary     # the load-bearing test
uv run pytest --cov-report=html     # open htmlcov/index.html
```

## The invariant

`llm_client.py` is the ONLY module that imports the OpenAI SDK. Enforced by lint rule. Every outbound LLM call is verified by Presidio in fail-closed mode before transmission. See `tests/test_trust_boundary.py`.
