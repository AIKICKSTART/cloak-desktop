#!/usr/bin/env bash
# cloak-acrobat VPS bootstrap — idempotent, safe to re-run.
# Target: Ubuntu 22.04 LTS on IONOS VPS L (4 vCPU / 8 GB / 160 GB).
# Run as root on first login:
#   curl -fsSL https://raw.githubusercontent.com/verridian-ai-enterprise/cloak-for-acrobat/main/ops/bootstrap.sh | bash
# Or copy this file up and: sudo bash /root/bootstrap.sh
set -euo pipefail

DOMAIN="cloak-acrobat.verridian.ai"
ADMIN_EMAIL="daniel.fleuren@verridian.ai"
APP_USER="cloak"
APP_HOME="/home/${APP_USER}"
REPO_DIR="${APP_HOME}/cloak-for-acrobat"
SIDECAR_PORT=8000
FRONTEND_PORT=3000

log() { echo -e "\033[1;36m==> $*\033[0m"; }

# --- 1. System update + base packages ---
log "apt update + upgrade"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get upgrade -y
apt-get install -y \
  build-essential git curl wget unzip jq ca-certificates \
  ufw fail2ban nginx certbot python3-certbot-nginx \
  software-properties-common pkg-config \
  libssl-dev libffi-dev libpq-dev \
  libgl1 libglib2.0-0 \
  rsync cron logrotate htop

# --- 2. Python 3.12 (deadsnakes PPA) ---
# Install alongside the OS Python 3.10; do NOT move `/usr/bin/python3` to
# 3.12 — Ubuntu's apt hooks (command-not-found, unattended-upgrades) are
# built against 3.10's `apt_pkg` bindings and break silently if `python3`
# is repointed. The sidecar venv references `python3.12` directly
# (see step 8) so nothing in the stack needs `python3 = 3.12`.
log "Python 3.12 (alongside OS 3.10)"
add-apt-repository -y ppa:deadsnakes/ppa
apt-get update -y
apt-get install -y python3.12 python3.12-venv python3.12-dev

# --- 3. Node.js 20 (NodeSource) ---
log "Node.js 20"
if ! command -v node >/dev/null 2>&1 || [[ "$(node -v)" != v20* ]]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
  apt-get install -y nodejs
fi
npm install -g pnpm

# --- 4. Application user ---
log "App user: ${APP_USER}"
if ! id "${APP_USER}" &>/dev/null; then
  adduser --disabled-password --gecos "" "${APP_USER}"
  usermod -aG www-data "${APP_USER}"
fi
mkdir -p "${APP_HOME}/.ssh"
# Reuse the same ed25519 key we gave IONOS for root so CI can deploy to this user.
cp /root/.ssh/authorized_keys "${APP_HOME}/.ssh/authorized_keys" 2>/dev/null || true
chown -R "${APP_USER}:${APP_USER}" "${APP_HOME}/.ssh"
chmod 700 "${APP_HOME}/.ssh"
chmod 600 "${APP_HOME}/.ssh/authorized_keys" || true

# --- 4b. Passwordless sudo for deploy user (narrow allowlist) ---
# deploy.yml SSHes in as ${APP_USER} and runs `sudo systemctl restart …`
# + `sudo bash ops/install-pi-proxy.sh`. Non-interactive SSH has no TTY,
# so sudo with a password would block forever. Grant NOPASSWD ONLY for
# the exact binaries the deploy step needs — not a blanket pass.
log "Passwordless sudo allowlist for ${APP_USER}"
# sudo matches commands literally against the PATH-resolved binary. On Ubuntu
# 22.04 /bin and /usr/bin are merged but `which systemctl` is /usr/bin/... —
# allow both so the rule matches regardless of how sudo resolves the name.
cat >/etc/sudoers.d/cloak-deploy <<EOF
${APP_USER} ALL=(root) NOPASSWD: /usr/bin/systemctl restart cloak-*, /usr/bin/systemctl is-active cloak-*, /usr/bin/systemctl daemon-reload, /usr/bin/bash ${REPO_DIR}/ops/install-pi-proxy.sh, /bin/systemctl restart cloak-*, /bin/systemctl is-active cloak-*, /bin/systemctl daemon-reload, /bin/bash ${REPO_DIR}/ops/install-pi-proxy.sh
EOF
chmod 440 /etc/sudoers.d/cloak-deploy
visudo -c -f /etc/sudoers.d/cloak-deploy

# --- 5. Firewall (UFW) ---
log "UFW firewall"
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# --- 6. fail2ban for SSH ---
log "fail2ban"
systemctl enable --now fail2ban

# --- 7. Clone repo (empty initially; deploy.yml rsyncs real build) ---
log "Repo scaffold at ${REPO_DIR}"
sudo -u "${APP_USER}" mkdir -p "${REPO_DIR}/sidecar" "${REPO_DIR}/frontend"

# --- 8. Sidecar venv placeholder (deploy.yml will install deps) ---
sudo -u "${APP_USER}" bash <<EOSU
cd "${REPO_DIR}/sidecar"
python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip wheel
EOSU

# --- 8b. uv (dep resolver used by deploy.yml on the VPS build step) ---
if ! command -v uv >/dev/null 2>&1; then
  log "uv (astral) for VPS-side builds"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  # uv installs to /root/.local/bin by default, but /root is mode 700 so cloak
  # user can't traverse it — a symlink there resolves broken for non-root.
  # Copy the real binary into /usr/local/bin so it's world-readable.
  install -m 755 /root/.local/bin/uv /usr/local/bin/uv
fi

# --- 8c. CLOAK_LOCAL_API_TOKEN — shared frontend↔sidecar bearer token ---
# The sidecar's /api/* surface includes raw-PII endpoints (/api/reveal,
# /api/ledger, /api/pii/chips). Public traffic must ONLY reach it via the
# Next.js route handlers, which inject this token server-side
# (frontend/lib/sidecar-client.ts bearerHeaders()). Generate once at
# provision time; it lives outside the repo tree so deploy.yml's rsync
# never clobbers it. Both systemd units load it (below) AFTER their repo
# env file — last EnvironmentFile wins in systemd, so frontend + sidecar
# always agree on the token even if a deploy secret carries a stale value.
log "Local API token at /etc/cloak/local-api-token.env"
mkdir -p /etc/cloak
chmod 755 /etc/cloak   # dir traversable so deploy preflight can test -e; file stays root-only
if [[ ! -s /etc/cloak/local-api-token.env ]]; then
  printf 'CLOAK_LOCAL_API_TOKEN=%s\n' "$(openssl rand -hex 32)" > /etc/cloak/local-api-token.env
fi
chmod 600 /etc/cloak/local-api-token.env

# --- 9. systemd: cloak-sidecar (FastAPI via uvicorn) ---
log "systemd unit: cloak-sidecar"
cat >/etc/systemd/system/cloak-sidecar.service <<EOF
[Unit]
Description=Cloak sidecar (FastAPI) — local trust boundary
After=network.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${REPO_DIR}/sidecar
EnvironmentFile=-${REPO_DIR}/sidecar/.env
# Provisioned token (step 8c) listed last so it wins over sidecar/.env.
EnvironmentFile=/etc/cloak/local-api-token.env
# --workers 1: the session store is an in-process dict (app/session.py).
# Multiple workers split the state and a document uploaded on worker A
# disappears on worker B's /api/extract or /api/replace. This is a
# single-user demo; if multi-user is needed, move the store to Redis.
ExecStart=/usr/local/bin/uv --project ${REPO_DIR}/sidecar run uvicorn app.main:app --host 127.0.0.1 --port ${SIDECAR_PORT} --workers 1
# Writable state dir for uploaded PDFs (see app/session.py SessionStore).
# Systemd creates /var/lib/cloak-sidecar with ownership = ${APP_USER} and
# exposes it via $STATE_DIRECTORY. We then point the sidecar at it below.
StateDirectory=cloak-sidecar
Environment=CLOAK_UPLOAD_DIR=/var/lib/cloak-sidecar/uploads
Restart=on-failure
RestartSec=5
# Resource hints — leave plenty for Next.js + pi agent
MemoryMax=4G

[Install]
WantedBy=multi-user.target
EOF

# --- 10. systemd: cloak-frontend (Next.js production) ---
log "systemd unit: cloak-frontend"
cat >/etc/systemd/system/cloak-frontend.service <<EOF
[Unit]
Description=Cloak frontend (Next.js)
After=network.target cloak-sidecar.service

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${REPO_DIR}/frontend
EnvironmentFile=-${REPO_DIR}/frontend/.env.production
# Provisioned token (step 8c) listed last so it wins over .env.production —
# the route handlers read process.env.CLOAK_LOCAL_API_TOKEN (bearerHeaders()).
EnvironmentFile=/etc/cloak/local-api-token.env
Environment=NODE_ENV=production
Environment=PORT=${FRONTEND_PORT}
ExecStart=${REPO_DIR}/frontend/node_modules/.bin/next start -p ${FRONTEND_PORT}
Restart=on-failure
RestartSec=5
MemoryMax=2G

[Install]
WantedBy=multi-user.target
EOF

# --- 11. nginx reverse proxy ---
log "nginx reverse proxy for ${DOMAIN}"
cat >/etc/nginx/sites-available/cloak <<EOF
server {
    listen 80;
    server_name ${DOMAIN};
    client_max_body_size 50M;

    # Frontend (Next.js)
    location / {
        proxy_pass http://127.0.0.1:${FRONTEND_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # ALL /api/* goes to the Next.js frontend — NEVER to the sidecar.
    # The sidecar serves raw-PII endpoints (/api/reveal, /api/ledger,
    # /api/pii/chips) and must stay loopback-only; the Next.js route
    # handlers (frontend/app/api/*) proxy each call to the sidecar and
    # inject the CLOAK_LOCAL_API_TOKEN bearer server-side (step 8c).
    # This also covers /api/demo-launch/ (a Next.js BFF route). Separate
    # from "location /" for the streaming directives: SSE from /api/ask
    # must pass through unbuffered.
    location /api/ {
        proxy_pass http://127.0.0.1:${FRONTEND_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        # Streaming responses (SSE from /api/ask)
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 600s;
    }
}
EOF
ln -sf /etc/nginx/sites-available/cloak /etc/nginx/sites-enabled/cloak
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

# --- 12. Let's Encrypt certificate ---
log "Let's Encrypt for ${DOMAIN}"
# Skip if domain not yet pointed — user must update IONOS DNS A record first.
if host "${DOMAIN}" | grep -q "$(curl -s ifconfig.me)"; then
  certbot --nginx --non-interactive --agree-tos --email "${ADMIN_EMAIL}" \
    --domains "${DOMAIN}" --redirect
else
  log "WARNING: ${DOMAIN} does not resolve to this server yet."
  log "Update IONOS DNS A record to $(curl -s ifconfig.me), then run:"
  log "  certbot --nginx -d ${DOMAIN} --email ${ADMIN_EMAIL} --agree-tos --redirect"
fi

# --- 13. Enable services (sidecar + frontend; pi-proxy installed on first deploy) ---
log "Enable systemd units"
systemctl daemon-reload
systemctl enable cloak-sidecar cloak-frontend
# Do NOT start yet — no app code on disk. deploy.yml will rsync + build + start.
# cloak-pi-proxy unit is created by ops/install-pi-proxy.sh on first deploy
# (needs the repo tree + .pi-agent archive to be in place first).

# --- 14. Summary ---
log "Bootstrap complete."
echo
echo "Next steps:"
echo "  1. Update IONOS DNS: ${DOMAIN} A record → $(curl -s ifconfig.me)"
echo "  2. Re-run: certbot --nginx -d ${DOMAIN} --email ${ADMIN_EMAIL} --agree-tos --redirect"
echo "  3. In GitHub repo, add secrets: ORACLE_DEPLOY_SSH_KEY (private), DEPLOY_HOST=$(curl -s ifconfig.me), DEPLOY_USER=${APP_USER}"
echo "  4. Push to main → CI builds + rsyncs + restarts services."
