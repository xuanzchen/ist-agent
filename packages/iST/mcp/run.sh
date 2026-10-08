#!/usr/bin/env bash
# Start the iST MCP server with this installation's environment and contracts.
#   --with-memory   attach the memory folder (IST_MEMORY_DIR, default docs/drafts/memory), unless
#                   the workspace holds .ist/memory-off
#   --tools run     serve start_run and record_experience instead of the read-only tools
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd -P)
export IST_WORKSPACE="${IST_WORKSPACE:-$PWD}"
export IST_WRITE_ROOTS="${IST_WRITE_ROOTS:-$IST_WORKSPACE}"   # runs may write only here unless widened
args=(--contracts "$root/docs/drafts/contracts")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-memory)
      [[ -e "$IST_WORKSPACE/.ist/memory-off" ]] || args+=(--memory "${IST_MEMORY_DIR:-$root/docs/drafts/memory}"); shift ;;
    --tools) args+=(--tools "$2"); shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
exec "${IST_MCP_PYTHON:-$root/.local/envs/mcp/bin/python}" "$root/packages/iST/mcp/server.py" "${args[@]}"
