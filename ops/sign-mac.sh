#!/usr/bin/env bash
# Codesign + notarize + staple a built Cloak .app bundle.
# Implements ADR-0005 (Apple chain).
#
# Usage:
#   ops/sign-mac.sh <path-to-Cloak.app>
#
# Required env (all populated by GitHub Actions secrets in CI):
#   APPLE_SIGNING_IDENTITY  Developer ID Application: ... (full keychain identity)
#   APPLE_TEAM_ID            10-character team ID
#   APPLE_ID                 apple-id email used for notarytool auth
#   APPLE_PASSWORD           app-specific password (not the iCloud password)
#
# Notarization waits inline; release pipelines should set a 30-minute job
# timeout to absorb Apple-side queue spikes.

set -euo pipefail

APP_PATH="${1:?usage: ops/sign-mac.sh <path-to-Cloak.app>}"
APPLE_SIGNING_IDENTITY="${APPLE_SIGNING_IDENTITY:?APPLE_SIGNING_IDENTITY env required}"
APPLE_TEAM_ID="${APPLE_TEAM_ID:?APPLE_TEAM_ID env required}"
APPLE_ID="${APPLE_ID:?APPLE_ID env required}"
APPLE_PASSWORD="${APPLE_PASSWORD:?APPLE_PASSWORD env required}"

if [[ ! -d "$APP_PATH" ]]; then
  echo "error: $APP_PATH does not exist or is not a directory (.app)" >&2
  exit 1
fi

ENTITLEMENTS="$(cd "$(dirname "$0")/.." && pwd)/desktop/src-tauri/entitlements.plist"
if [[ ! -f "$ENTITLEMENTS" ]]; then
  echo "error: entitlements file not found at $ENTITLEMENTS" >&2
  exit 1
fi

echo "==> codesign $APP_PATH"
codesign --deep --force --options=runtime --timestamp \
  --entitlements "$ENTITLEMENTS" \
  --sign "$APPLE_SIGNING_IDENTITY" \
  "$APP_PATH"

ZIP_DIR="$(mktemp -d)"
ZIP_PATH="$ZIP_DIR/Cloak.zip"
trap 'rm -rf "$ZIP_DIR"' EXIT

echo "==> ditto into $ZIP_PATH for notarytool"
ditto -c -k --keepParent "$APP_PATH" "$ZIP_PATH"

echo "==> xcrun notarytool submit (waits for Apple)"
xcrun notarytool submit "$ZIP_PATH" \
  --apple-id "$APPLE_ID" \
  --password "$APPLE_PASSWORD" \
  --team-id "$APPLE_TEAM_ID" \
  --wait

echo "==> xcrun stapler staple"
xcrun stapler staple "$APP_PATH"

echo "==> codesign + Gatekeeper assessment"
codesign --verify --deep --strict --verbose=2 "$APP_PATH"
spctl --assess --verbose "$APP_PATH"

echo "ok: $APP_PATH signed, notarized, stapled, and Gatekeeper-accepted."
