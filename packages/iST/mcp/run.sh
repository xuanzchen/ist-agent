#!/usr/bin/env bash
# Start the iST MCP server (server.py) for Magenta or another MCP host.
#   --with-memory   attach the memory folder (a workspace holding .ist/memory-off still runs
#                   without memory; the server decides per call)
#   --tools run     serve start_run and record_experience instead of the read-only tools
# Contracts are searched, the first match winning, in IST_CONTRACTS; the development checkout's
# contracts/ (when this package sits in its repository); ~/.magenta/ist/contracts (generated or
# updated on this machine); the package's own contracts/. Memory: IST_MEMORY_DIR, else the
# checkout's memory/, else ~/.magenta/ist/memory. Python: IST_MCP_PYTHON, else the checkout's
# .local/envs/mcp, else ~/.magenta/ist/env, else python3 (each needs the mcp and PyYAML modules).
# Magenta passes tool processes only a few variables (HOME among them), so these defaults matter.
# Inside a benchmark sandbox, which hides the contracts and memory from the session, the server
# runs outside it and this script only relays to it, through /tmp/ist-mcp/{read,run}.sock (a socket
# of this user; experiments/memory/run_task.py contract_servers, which also puts a socat there for
# nodes without one).
set -euo pipefail
relay=/tmp/ist-mcp/read.sock
[[ " $* " == *" --tools run "* ]] && relay=/tmp/ist-mcp/run.sock
if [[ -S $relay && -O $relay ]]; then exec "$(command -v socat || echo /tmp/ist-mcp/socat)" STDIO "UNIX-CONNECT:$relay"; fi
pkg=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
repo=$(cd "$pkg/../.." && pwd -P)
user="$HOME/.magenta/ist"
dev=false
[[ "$(basename "$(dirname "$pkg")")" == packages && -d "$repo/.git" && -d "$repo/contracts" ]] && dev=true
args=()
[[ -n "${IST_CONTRACTS:-}" ]] && args+=(--contracts "$IST_CONTRACTS")
$dev && args+=(--contracts "$repo/contracts")
[[ -d "$user/contracts" ]] && args+=(--contracts "$user/contracts")
[[ -d "$pkg/contracts" ]] && args+=(--contracts "$pkg/contracts")
[[ ${#args[@]} -gt 0 ]] || { echo "no contracts: set IST_CONTRACTS or put them in $user/contracts" >&2; exit 2; }
memory="${IST_MEMORY_DIR:-}"
[[ -n "$memory" ]] || { if $dev; then memory="$repo/memory"; else memory="$user/memory"; fi; }
python="${IST_MCP_PYTHON:-}"
if [[ -z "$python" ]]; then
  candidates=("$user/env/bin/python")
  $dev && candidates=("$repo/.local/envs/mcp/bin/python" "${candidates[@]}")
  for candidate in "${candidates[@]}"; do
    if [[ -x "$candidate" ]]; then python="$candidate"; break; fi
  done
  python="${python:-python3}"
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-memory) mkdir -p "$memory"; args+=(--memory "$memory"); shift ;;
    --tools) args+=(--tools "$2"); shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
exec "$python" "$pkg/mcp/server.py" "${args[@]}"
