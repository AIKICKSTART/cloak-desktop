#!/usr/bin/env bash
# Build a tauri-plugin-updater manifest from a set of signed,
# released artifacts. Implements R3 manifest assembly per ADR-0006.
#
# Usage:
#   ops/build-updater-manifest.sh \
#     --version 0.2.0 \
#     --notes "Initial public release..." \
#     --pub-date 2026-05-15T10:00:00Z \
#     --darwin-aarch64-url URL --darwin-aarch64-sig PATH \
#     --darwin-x86_64-url URL --darwin-x86_64-sig PATH \
#     --windows-x86_64-url URL --windows-x86_64-sig PATH \
#     --linux-x86_64-url URL --linux-x86_64-sig PATH \
#     --output stable.json
#
# Expected runtime: GitHub Actions desktop-release.yml after the
# matrix builds + sign scripts complete. The signed `*.sig` files
# come from `tauri build` itself when `TAURI_SIGNING_PRIVATE_KEY` is
# set in the build env.
#
# Output JSON shape:
#   {
#     "version": "0.2.0",
#     "notes": "...",
#     "pub_date": "ISO-8601",
#     "platforms": {
#       "darwin-aarch64": { "signature": "...", "url": "..." },
#       "darwin-x86_64":  { "signature": "...", "url": "..." },
#       "windows-x86_64": { "signature": "...", "url": "..." },
#       "linux-x86_64":   { "signature": "...", "url": "..." }
#     }
#   }

set -euo pipefail

VERSION=""
NOTES=""
PUB_DATE=""
DARWIN_AARCH64_URL=""
DARWIN_AARCH64_SIG=""
DARWIN_X86_64_URL=""
DARWIN_X86_64_SIG=""
WINDOWS_X86_64_URL=""
WINDOWS_X86_64_SIG=""
LINUX_X86_64_URL=""
LINUX_X86_64_SIG=""
OUTPUT=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)             VERSION="$2"; shift 2 ;;
    --notes)               NOTES="$2"; shift 2 ;;
    --pub-date)            PUB_DATE="$2"; shift 2 ;;
    --darwin-aarch64-url)  DARWIN_AARCH64_URL="$2"; shift 2 ;;
    --darwin-aarch64-sig)  DARWIN_AARCH64_SIG="$2"; shift 2 ;;
    --darwin-x86_64-url)   DARWIN_X86_64_URL="$2"; shift 2 ;;
    --darwin-x86_64-sig)   DARWIN_X86_64_SIG="$2"; shift 2 ;;
    --windows-x86_64-url)  WINDOWS_X86_64_URL="$2"; shift 2 ;;
    --windows-x86_64-sig)  WINDOWS_X86_64_SIG="$2"; shift 2 ;;
    --linux-x86_64-url)    LINUX_X86_64_URL="$2"; shift 2 ;;
    --linux-x86_64-sig)    LINUX_X86_64_SIG="$2"; shift 2 ;;
    --output)              OUTPUT="$2"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
done

: "${VERSION:?--version required}"
: "${PUB_DATE:?--pub-date required}"
: "${OUTPUT:?--output required}"

read_sig() {
  local sig_path="$1"
  if [[ -z "$sig_path" ]]; then
    echo ""
    return
  fi
  if [[ ! -f "$sig_path" ]]; then
    echo "error: signature file not found: $sig_path" >&2
    exit 1
  fi
  cat "$sig_path"
}

DARWIN_AARCH64_SIG_BODY=$(read_sig "$DARWIN_AARCH64_SIG")
DARWIN_X86_64_SIG_BODY=$(read_sig "$DARWIN_X86_64_SIG")
WINDOWS_X86_64_SIG_BODY=$(read_sig "$WINDOWS_X86_64_SIG")
LINUX_X86_64_SIG_BODY=$(read_sig "$LINUX_X86_64_SIG")

if ! command -v jq >/dev/null 2>&1; then
  echo "error: 'jq' is required to assemble JSON safely. Install jq and re-run." >&2
  exit 1
fi

jq -n \
  --arg version "$VERSION" \
  --arg notes "$NOTES" \
  --arg pub_date "$PUB_DATE" \
  --arg dam_url "$DARWIN_AARCH64_URL" --arg dam_sig "$DARWIN_AARCH64_SIG_BODY" \
  --arg dax_url "$DARWIN_X86_64_URL"  --arg dax_sig "$DARWIN_X86_64_SIG_BODY" \
  --arg win_url "$WINDOWS_X86_64_URL" --arg win_sig "$WINDOWS_X86_64_SIG_BODY" \
  --arg lin_url "$LINUX_X86_64_URL"   --arg lin_sig "$LINUX_X86_64_SIG_BODY" \
  '
    def maybe(url; sig):
      if (url == "" or sig == "") then null
      else { signature: sig, url: url }
      end;

    {
      version: $version,
      notes: $notes,
      pub_date: $pub_date,
      platforms: (
        {
          "darwin-aarch64": maybe($dam_url; $dam_sig),
          "darwin-x86_64":  maybe($dax_url; $dax_sig),
          "windows-x86_64": maybe($win_url; $win_sig),
          "linux-x86_64":   maybe($lin_url; $lin_sig)
        } | with_entries(select(.value != null))
      )
    }
  ' > "$OUTPUT"

echo "ok: manifest written to $OUTPUT"
