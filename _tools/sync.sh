#!/usr/bin/env bash
# Sync the workspace with its Git remote. Safe to run often; see _meta/sincronizacion.md.
#   _tools/sync.sh [--dry-run]
set -euo pipefail
TOOLS="$(cd "$(dirname "$0")" && pwd)"
cd "${AICONSOLE_HOME:-$TOOLS/..}"
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1

exec 9>"${TMPDIR:-/tmp}/optimia-sync.lock"
flock -n 9 || { echo "sync: another run is in progress"; exit 0; }

command -v git >/dev/null || { echo "sync: git not found"; exit 1; }
git rev-parse --git-dir >/dev/null 2>&1 || { echo "sync: not a git repository"; exit 1; }

if ! timeout 120 AICONSOLE_HOME="$PWD" python3 -I "$TOOLS/scan-secrets.py" >/dev/null; then
  echo "sync: stopped, possible secret found (run: python3 -I _tools/scan-secrets.py)"; exit 1
fi

if grep -rIqE '^(<<<<<<<|>>>>>>>) ' --exclude-dir=.git --exclude-dir=skills --exclude-dir=ecc --exclude-dir=_local .; then
  echo "sync: stopped, a file has conflict markers (search for '<<<<<<<')"; exit 1
fi

HAS_REMOTE=0; git remote | grep -q . && HAS_REMOTE=1
if [ "$DRY" = 1 ]; then
  echo "sync (dry run): would commit, pull --rebase and push"
  git status --short; exit 0
fi

# Commit first, so a clash shows up as a rebase conflict we can undo, never as markers in a file.
if [ -n "$(git status --porcelain)" ]; then
  # _local/ and _propuestas/ stay out through .gitignore (an :(exclude) pathspec on ignored paths makes git exit 1)
  { git check-ignore -q _local/x && git check-ignore -q _propuestas/x; } || { echo "sync: _local/ and _propuestas/ must be in .gitignore"; exit 1; }
  git add -A
  git commit --quiet -m "chore(sync): $(hostname) $(date -Iseconds)"
  echo "sync: committed local changes"
fi

if [ "$HAS_REMOTE" = 1 ]; then
  if ! git pull --rebase --quiet 2>/dev/null; then
    if [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; then
      git rebase --abort || true
      echo "sync: conflict with the remote. Nothing was pushed and your files are as they were."
      echo "      Resolve by hand: git pull --rebase, fix the files, git rebase --continue"
      exit 1
    fi
    echo "sync: no connection or remote unavailable, working offline"; exit 0
  fi
  git push --quiet 2>/dev/null && echo "sync: pushed" || echo "sync: push failed, will retry next time"
else
  echo "sync: no remote configured (see _sync/portal-host-remoto.md)"
fi
