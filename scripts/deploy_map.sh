#!/usr/bin/env bash
# Deploy web/ to Cloudflare Workers Static Assets.
#
# Auth: wrangler OAuth profile (default), or set CLOUDFLARE_API_TOKEN.
# The kuyacarlo.dev zone lives in the magallanes account
# (04a311dd63265e896ca15a8e8124f144); override CLOUDFLARE_ACCOUNT_ID if needed.
# Usage: scripts/deploy_map.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

export CLOUDFLARE_ACCOUNT_ID="${CLOUDFLARE_ACCOUNT_ID:-04a311dd63265e896ca15a8e8124f144}"

# Stage web/ with gzipped JSON so the live map does not download 17 MB uncompressed.
uv run python scripts/compress_web_data.py --src web --out dist/web >/dev/null

if [[ -n "${WRANGLER_BIN:-}" ]]; then
  WRANGLER=("$WRANGLER_BIN")
elif command -v wrangler >/dev/null 2>&1; then
  WRANGLER=("wrangler")
elif [[ -x "$HOME/projects/portfolio/node_modules/.bin/wrangler" ]]; then
  WRANGLER=("$HOME/projects/portfolio/node_modules/.bin/wrangler")
else
  WRANGLER=("pnpm" "dlx" "wrangler@4.113.0")
fi

if [[ -n "${WRANGLER_PROFILE:-}" ]]; then
  WRANGLER+=("--profile" "$WRANGLER_PROFILE")
fi

exec "${WRANGLER[@]}" deploy "$@"
