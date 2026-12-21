#!/usr/bin/env bash
# Run during agent setup and embedded in post-login setup for late credentials.
# Codex owns its TOML. Only pass the environment variable's name to the CLI.
set -eu
codex_cli=$(command -v codex || true)
if [ -z "$codex_cli" ]; then
    codex_cli=/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex
    [ -x "$codex_cli" ] || exit 0
fi

if [ -n "${NMEM_OPT_OUT:-}" ]; then
    "$codex_cli" mcp remove nowledge-mem
elif [ -n "${NMEM_API_KEY:-}" ]; then
    base="${NMEM_API_URL:-https://mem.lzhen.fun:9443/remote-api}"
    base=${base%/}
    "$codex_cli" mcp add nowledge-mem --url "${base%/mcp}/mcp" \
        --bearer-token-env-var NMEM_API_KEY
fi
