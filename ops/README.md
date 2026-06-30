# Ops — VPS lifecycle

Everything in this folder runs on the IONOS VPS (`cloak-acrobat.verridian.ai`, Ubuntu 22.04). Nothing here is wired into the frontend or sidecar runtime — it is provisioning + deploy glue only.

## Files

| File | Purpose | Invocation |
|---|---|---|
| `bootstrap.sh` | One-time VPS provisioning: apt packages, Python 3.12, Node 20, pnpm, uv, `cloak` user, UFW + fail2ban, nginx, certbot, systemd units, `CLOAK_LOCAL_API_TOKEN` at `/etc/cloak/local-api-token.env`. | `sudo bash ops/bootstrap.sh` — run once as root on a fresh VPS |
| `install-pi-proxy.sh` | Idempotent installer for `pi-openai-proxy` + `pi-coding-agent` + `pi-learn` globally via npm; writes the `cloak-pi-proxy.service` systemd unit. | Called by every deploy (`deploy.yml`); safe to re-run manually as `sudo bash ops/install-pi-proxy.sh` |
| `nginx-cloak.conf` | Reference copy of the nginx vhost bootstrap.sh installs. Source-of-truth for manual audits. | Read-only; bootstrap.sh writes the real config |

## Deploy model — build on VPS

Push to `main` → GitHub CI runs tests → `deploy.yml` triggers:

1. Checks out source on the Actions runner.
2. Writes production env files (`SIDECAR_ENV`, `FRONTEND_ENV` secrets) into `sidecar/.env` and `frontend/.env.production` on the runner.
3. Decodes the `PI_AGENT_ARCHIVE_B64` secret (base64 tarball of `.pi-agent/`) into `pi-agent.tar.gz`.
4. `rsync` of source tree to `cloak@<VPS>:cloak-for-acrobat/` — excluding `node_modules`, `.next`, `.venv`, `.pi-agent`, tests, fixtures.
5. `scp` of `pi-agent.tar.gz` separately.
6. Single SSH payload on the VPS:
   - Preflight: fail fast if `/etc/cloak/local-api-token.env` is missing (re-run `bootstrap.sh`).
   - Extract `pi-agent.tar.gz` into `.pi-agent/`.
   - `pnpm install --frozen-lockfile && pnpm --filter cloak-frontend run build`.
   - `cd sidecar && uv sync --frozen && uv run python -m spacy download en_core_web_sm`.
   - `sudo bash ops/install-pi-proxy.sh` (refresh pi-proxy install + systemd unit).
   - `sudo systemctl restart cloak-pi-proxy cloak-sidecar cloak-frontend`.
7. Smoke-test `https://cloak-acrobat.verridian.ai/api/health`.

Why build-on-VPS: halves wall-clock vs building-and-rsyncing artefacts, removes artefact-vs-source drift, VPS already has all the toolchain per `bootstrap.sh`.

## Required GitHub secrets

| Secret | Contents |
|---|---|
| `DEPLOY_HOST` | VPS public IP |
| `DEPLOY_USER` | `cloak` |
| `DEPLOY_SSH_KEY` | ed25519 private key (public half in `/home/cloak/.ssh/authorized_keys`) |
| `SIDECAR_ENV` | full `.env` contents for sidecar (NVIDIA_API_KEY, etc.) |
| `FRONTEND_ENV` | full `.env.production` for frontend |
| `PI_AGENT_ARCHIVE_B64` | `base64 -w 0 <(tar czf - -C <repo> .pi-agent)` |

To refresh the pi-agent archive secret from a local seed:

```bash
tar czf - --exclude='.pi-agent/skills' .pi-agent \
  | base64 -w 0 \
  | gh secret set PI_AGENT_ARCHIVE_B64 --env production
```

The `skills/` tree is excluded because it isn't required by the proxy (which only reads `auth.json` + `models.json` + `settings.json`) and its raw size pushes the base64 payload past GitHub's 48 KB per-secret cap.

## Systemd units

| Unit | Purpose | Listens on |
|---|---|---|
| `cloak-sidecar.service` | FastAPI (detection + replace + restore) | `127.0.0.1:8000` |
| `cloak-frontend.service` | Next.js production | `127.0.0.1:3000` |
| `cloak-pi-proxy.service` | OpenAI-compat bridge for pi agent | `127.0.0.1:4141` |

Only the frontend is reachable publicly through nginx (`/` **and** `/api/*` → frontend). The sidecar is loopback-only: browser `/api/*` calls hit the Next.js route handlers (`frontend/app/api/*`), which proxy to `127.0.0.1:8000` and inject the `CLOAK_LOCAL_API_TOKEN` bearer server-side. The token is provisioned by `bootstrap.sh` into `/etc/cloak/local-api-token.env` and loaded by both units (listed last, so it overrides the deploy-secret env files). Never proxy `/api/*` straight to the sidecar — `/api/reveal`, `/api/ledger` and `/api/pii/chips` return raw PII (audit S0). `cloak-pi-proxy` is loopback-only; the sidecar probes it at startup and exposes its model list through `/api/models`.

## Quick ops

```bash
# Status
sudo systemctl status cloak-pi-proxy cloak-sidecar cloak-frontend

# Follow logs
sudo journalctl -u cloak-sidecar -f --no-hostname

# Manual redeploy (dispatches deploy.yml)
gh workflow run deploy.yml --ref main

# Health
curl -fsS https://cloak-acrobat.verridian.ai/api/health
curl -fsS http://127.0.0.1:4141/v1/models   # on VPS only
```
