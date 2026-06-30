#!/usr/bin/env bash
# Install pi-openai-proxy + pi-coding-agent (community OpenAI-compat extension
# for pi agent) on the VPS and register the cloak-pi-proxy systemd unit.
#
# Idempotent. Safe to re-run on every deploy. Targets Ubuntu 22.04 on the
# IONOS VPS. Must be run with sudo (needs to place a unit file in
# /etc/systemd/system and reload systemd).
#
# Installs into the system-wide npm prefix so the ``cloak`` user can invoke
# ``pi-openai-proxy`` without needing a user-local npm install.
#
# The proxy reads auth.json / models.json / settings.json / extensions from
# ``PI_CODING_AGENT_DIR`` (set by scripts/pi-proxy.sh to ``$REPO/.pi-agent``).
# deploy.yml ships that dir to the VPS as a separate tarball secret.

set -euo pipefail

APP_USER="${APP_USER:-cloak}"
APP_HOME="/home/${APP_USER}"
REPO_DIR="${APP_HOME}/cloak-for-acrobat"
PI_AGENT_DIR="${REPO_DIR}/.pi-agent"
PROXY_PORT=4141

log() { echo -e "\033[1;36m==> $*\033[0m"; }

# --- 1. bun (runtime for pi-openai-proxy's Bun.serve) ---
if ! command -v bun >/dev/null 2>&1; then
  log "installing bun (system-wide via npm)"
  npm install -g bun
fi

# --- 2. pi CLI + OpenAI-compat proxy (idempotent; npm -g re-runs are no-ops
#     when already at latest) ---
log "installing pi-coding-agent + pi-openai-proxy + pi-learn"
npm install -g \
  @mariozechner/pi-coding-agent \
  @victor-software-house/pi-openai-proxy \
  @0xkobold/pi-learn

# --- 3. sanity: .pi-agent dir must exist (shipped by deploy.yml) ---
if [[ ! -d "${PI_AGENT_DIR}" ]]; then
  log "WARNING: ${PI_AGENT_DIR} not found — proxy will not start cleanly"
  log "deploy.yml should ship .pi-agent/ via the PI_AGENT_ARCHIVE_B64 secret"
fi
chown -R "${APP_USER}:${APP_USER}" "${PI_AGENT_DIR}" 2>/dev/null || true
chmod 700 "${PI_AGENT_DIR}" 2>/dev/null || true
chmod 600 "${PI_AGENT_DIR}"/*.json 2>/dev/null || true

# --- 4. systemd unit: cloak-pi-proxy ---
log "systemd unit: cloak-pi-proxy"
cat >/etc/systemd/system/cloak-pi-proxy.service <<EOF
[Unit]
Description=Cloak pi-openai-proxy — OpenAI-compat bridge for pi agent
Documentation=https://github.com/victor-software-house/pi-openai-proxy
After=network.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${REPO_DIR}
Environment=PI_CODING_AGENT_DIR=${PI_AGENT_DIR}
Environment=PORT=${PROXY_PORT}
ExecStart=/usr/bin/pi-openai-proxy
Restart=on-failure
RestartSec=5
# Conservative; proxy is Bun-based and small.
MemoryMax=512M

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable cloak-pi-proxy

log "cloak-pi-proxy installed. Start/restart separately."
