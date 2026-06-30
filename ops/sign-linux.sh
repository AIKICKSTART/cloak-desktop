#!/usr/bin/env bash
# Detached-sign a Linux artifact (.AppImage / .deb / .rpm) with the
# project GPG key. Emits "<artifact>.asc" alongside the artifact.
# Implements ADR-0005 (GPG chain).
#
# Usage:
#   ops/sign-linux.sh <artifact-path>
#
# Required env (CI pulls from GitHub Actions secrets):
#   GPG_PRIVATE_KEY    armored private key block
#   GPG_PASSPHRASE     passphrase (use empty string only if the key
#                       has no passphrase — strongly discouraged)
#
# Pubkey for downstream verification lives at:
#   https://releases.verridian.ai/pubkey.asc

set -euo pipefail

ARTIFACT="${1:?usage: ops/sign-linux.sh <artifact-path>}"

if [[ ! -f "$ARTIFACT" ]]; then
  echo "error: artifact not found: $ARTIFACT" >&2
  exit 1
fi

: "${GPG_PRIVATE_KEY:?GPG_PRIVATE_KEY env required}"
: "${GPG_PASSPHRASE:?GPG_PASSPHRASE env required}"

# Use a scratch GNUPGHOME so this script does not pollute (or depend
# on) the runner's existing keyring.
GNUPGHOME_DIR="$(mktemp -d)"
export GNUPGHOME="$GNUPGHOME_DIR"
chmod 700 "$GNUPGHOME_DIR"
trap 'rm -rf "$GNUPGHOME_DIR"' EXIT

echo "==> import GPG private key into scratch keyring"
echo "$GPG_PRIVATE_KEY" | gpg --batch --quiet --import

SIG_PATH="${ARTIFACT}.asc"
rm -f "$SIG_PATH"

echo "==> gpg --detach-sign --armor $ARTIFACT"
gpg --batch --yes --pinentry-mode loopback \
    --passphrase "$GPG_PASSPHRASE" \
    --detach-sign --armor \
    --output "$SIG_PATH" \
    "$ARTIFACT"

echo "==> gpg --verify $SIG_PATH"
gpg --batch --verify "$SIG_PATH" "$ARTIFACT"

echo "ok: $ARTIFACT signed → $SIG_PATH"
