#!/usr/bin/env bash
# Verify a Cloak Linux artifact's GPG signature against the project
# public key. Run on a clean Linux VM as the final R7 dry-run gate;
# users run an equivalent flow against the published pubkey.
#
# Usage:
#   ops/verify-linux.sh <artifact-path>
#
# Optional env:
#   PUBKEY_PATH   path to ASCII-armored pubkey file. Defaults to
#                 https://releases.verridian.ai/pubkey.asc fetched
#                 into a tempfile.

set -euo pipefail

ARTIFACT="${1:?usage: ops/verify-linux.sh <artifact-path>}"
SIG="${ARTIFACT}.asc"

if [[ ! -f "$ARTIFACT" ]]; then
  echo "error: artifact not found: $ARTIFACT" >&2
  exit 1
fi

if [[ ! -f "$SIG" ]]; then
  echo "error: signature not found: $SIG" >&2
  echo "Did you run ops/sign-linux.sh against this artifact first?" >&2
  exit 1
fi

GNUPGHOME_DIR="$(mktemp -d)"
export GNUPGHOME="$GNUPGHOME_DIR"
chmod 700 "$GNUPGHOME_DIR"
trap 'rm -rf "$GNUPGHOME_DIR"' EXIT

PUBKEY="${PUBKEY_PATH:-}"
if [[ -z "$PUBKEY" ]]; then
  PUBKEY="$GNUPGHOME_DIR/pubkey.asc"
  echo "==> fetching pubkey from releases.verridian.ai"
  curl --fail --silent --show-error --output "$PUBKEY" \
    https://releases.verridian.ai/pubkey.asc
fi

echo "==> import pubkey"
gpg --batch --quiet --import "$PUBKEY"

echo "==> gpg --verify $SIG $ARTIFACT"
gpg --batch --verify "$SIG" "$ARTIFACT"

echo "ok: $ARTIFACT signature verifies against the published Cloak pubkey."
