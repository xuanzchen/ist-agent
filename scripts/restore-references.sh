#!/bin/bash
# Restore clean upstream checkouts, never overwrite an existing checkout.
# Usage: bash scripts/restore-references.sh WORKSPACE [references/Pystar ...]
set -euo pipefail
script_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
manifest="$script_root/../config/external-repositories.tsv"
workspace_root="${1:?Supply a destination workspace directory}"
shift
declare -A selected=()
for relative in "$@"; do
    if [[ ! "$relative" =~ ^(references|magenta)/[A-Za-z0-9_-]+$ ]] ||
       ! awk -F '\t' -v wanted="$relative" '$1 == wanted { found = 1 } END { exit !found }' "$manifest"; then
        echo "Unknown external repository selection: $relative" >&2
        exit 2
    fi
    selected["$relative"]=1
done
mkdir -p -- "$workspace_root"
workspace_root="$(cd -- "$workspace_root" && pwd)"
while IFS=$'\t' read -r relative source_url revision extra; do
    [[ -z "$relative" || "$relative" == \#* ]] && continue
    if [[ ! "$relative" =~ ^(references|magenta)/[A-Za-z0-9_-]+$ ||
          ! "$revision" =~ ^[0-9a-f]{40}$ || -n "${extra:-}" ]]; then
        echo "Invalid external repository record" >&2
        exit 2
    fi
    if (( $# > 0 )) && [[ -z "${selected[$relative]+present}" ]]; then
        continue
    fi
    destination="$workspace_root/$relative"
    if [[ -e "$destination" || -L "$destination" ]]; then
        if [[ ! -d "$destination/.git" || -L "$destination" ]]; then
            echo "Refusing to replace existing path: $relative" >&2
            exit 2
        fi
        if [[ "$(git -C "$destination" rev-parse HEAD)" != "$revision" ||
              -n "$(git -C "$destination" status --porcelain --untracked-files=all)" ]]; then
            echo "Existing checkout is dirty or has a different revision: $relative" >&2
            exit 2
        fi
        echo "Verified existing checkout: $relative $revision"
        continue
    fi
    mkdir -p -- "$(dirname -- "$destination")"
    git clone --no-checkout -- "$source_url" "$destination"
    if ! git -C "$destination" cat-file -e "$revision^{commit}"; then
        git -C "$destination" fetch origin "$revision"
    fi
    git -C "$destination" checkout --detach "$revision"
    [[ "$(git -C "$destination" rev-parse HEAD)" == "$revision" ]]
    echo "Restored: $relative $revision"
done < "$manifest"
