#!/usr/bin/env bash
# Generate the Tauri updater signing keypair. Implements ADR-0006's
# pubkey pinning model — the public half lives in tauri.conf.json,
# the private half lives in the GitHub Actions secret
# `TAURI_SIGNING_PRIVATE_KEY` only.
#
# Usage:
#   ops/generate-updater-key.sh [<output-dir>]
#
# Default output-dir: ~/.tauri-cloak-updater. The script refuses to
# overwrite an existing keypair.
#
# Post-generation manual steps (script does NOT do these):
#   1. Copy <out>/cloak-updater.pub  →  tauri.conf.json
#                                        plugins.updater.pubkey
#      (replace the REPLACE_WITH_TAURI_PUBKEY_... placeholder)
#   2. Upload <out>/cloak-updater.key  →  GitHub repo secret
#                                          TAURI_SIGNING_PRIVATE_KEY
#   3. Upload the password used at generation time  →  GitHub repo
#      secret  TAURI_SIGNING_PRIVATE_KEY_PASSWORD
#   4. Wipe the local copy:
#        shred -u <out>/cloak-updater.key
#        rm <out>/cloak-updater.pub  (after copying into tauri.conf.json)
#
# Rotation: requires a manual install of a new app version because
# the pubkey is pinned in the bundled config — intentional friction
# (ADR-0006).

set -euo pipefail

OUT_DIR="${1:-$HOME/.tauri-cloak-updater}"
PUB_PATH="$OUT_DIR/cloak-updater.pub"
KEY_PATH="$OUT_DIR/cloak-updater.key"

if [[ -f "$PUB_PATH" || -f "$KEY_PATH" ]]; then
  echo "error: $OUT_DIR already contains a keypair. Refusing to overwrite." >&2
  echo "       Move or delete the existing files before re-running." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"

if ! command -v tauri >/dev/null 2>&1; then
  echo "error: 'tauri' CLI not on PATH. Install with:" >&2
  echo "         pnpm add -g @tauri-apps/cli" >&2
  exit 1
fi

echo "==> tauri signer generate"
echo "    You will be prompted for a passphrase. Use a long random string."
echo "    Save it to your password manager AND to the GitHub secret"
echo "    TAURI_SIGNING_PRIVATE_KEY_PASSWORD."
echo
tauri signer generate --write-keys "$OUT_DIR/cloak-updater"

if [[ ! -f "$PUB_PATH" || ! -f "$KEY_PATH" ]]; then
  echo "error: tauri signer generate did not produce both files at $OUT_DIR" >&2
  exit 1
fi

chmod 600 "$KEY_PATH"
chmod 644 "$PUB_PATH"

echo
echo "ok: keypair generated at $OUT_DIR"
echo "    next manual steps are documented in ops/generate-updater-key.sh"
echo "    DO NOT commit either file to git."
