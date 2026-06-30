#!/usr/bin/env bash
# Re-verify a previously-signed + stapled Cloak.app bundle. Run on a
# clean macOS VM as the final R5 dry-run gate.
#
# Usage:
#   ops/verify-mac.sh <path-to-Cloak.app>
#
# Exits non-zero on any failure so CI can fail loudly.

set -euo pipefail

APP_PATH="${1:?usage: ops/verify-mac.sh <path-to-Cloak.app>}"

if [[ ! -d "$APP_PATH" ]]; then
  echo "error: $APP_PATH does not exist or is not a directory" >&2
  exit 1
fi

echo "==> codesign --verify --deep --strict"
codesign --verify --deep --strict --verbose=2 "$APP_PATH"

echo "==> stapler validate"
xcrun stapler validate "$APP_PATH"

echo "==> spctl assessment"
spctl --assess --verbose "$APP_PATH"

echo "ok: $APP_PATH passes Gatekeeper + stapler + codesign verification."
