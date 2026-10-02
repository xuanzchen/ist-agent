#!/usr/bin/env bash
# Start the iST MCP server with this installation's environment and contracts.
# --with-memory attaches docs/drafts/memory; without it no memory is returned.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd -P)
args=(--contracts "$root/docs/drafts/contracts")
if [[ "${1:-}" == --with-memory ]]; then args+=(--memory "$root/docs/drafts/memory"); fi
exec "${IST_MCP_PYTHON:-$root/.local/envs/mcp/bin/python}" "$root/packages/iST/mcp/server.py" "${args[@]}"
