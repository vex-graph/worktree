#!/usr/bin/env bash
set -u

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
INTERVAL="${AUTO_PUSH_INTERVAL:-2}"

push_repo() {
    local repo="$1"
    local name="${repo#"$ROOT"/}"
    [ "$repo" = "$ROOT" ] && name="(worktree)"

    local upstream
    upstream=$(git -C "$repo" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null) || return 0

    local ahead
    ahead=$(git -C "$repo" rev-list --count "${upstream}..HEAD" 2>/dev/null) || return 0

    if [ "$ahead" -gt 0 ]; then
        local ts
        ts=$(date '+%H:%M:%S')
        echo "[$ts] pushing $name ($ahead commit(s) ahead of $upstream)..."
        if git -C "$repo" push; then
            echo "[$ts] pushed $name OK"
        else
            echo "[$ts] FAILED pushing $name" >&2
        fi
    fi
}

scan_and_push() {
    push_repo "$ROOT"
    for d in "$ROOT/lib" "$ROOT/rust" "$ROOT"/vex/* "$ROOT"/vex/graphvex/*; do
        [ -d "$d/.git" ] || [ -f "$d/.git" ] || continue
        push_repo "$d"
    done
}

echo "Watching $ROOT every ${INTERVAL}s for unpushed commits (Ctrl+C to stop)..."
while true; do
    scan_and_push
    sleep "$INTERVAL"
done
