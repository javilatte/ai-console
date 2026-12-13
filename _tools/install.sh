#!/usr/bin/env bash
# Link the skills into the folders your AI tools read. Dry run by default.
#   _tools/install.sh           show what it would do
#   _tools/install.sh --apply   do it
# Nothing is copied: a link keeps one home for every skill. Existing entries are never replaced.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APPLY=0; [ "${1:-}" = "--apply" ] && APPLY=1

for target in "$HOME/.claude/skills" "$HOME/.agents/skills"; do
  # Own and vendored skills, plus the ECC ones listed in skills/ecc/ACTIVAS (each linked skill
  # costs context in every session, so the other ECC skills are read on demand).
  list=("$ROOT"/skills/*/)
  while read -r a; do [ -n "$a" ] && list+=("$ROOT/skills/ecc/$a/"); done < "$ROOT/skills/ecc/ACTIVAS"
  for skill in "${list[@]}"; do
    name="$(basename "$skill")"
    [ -f "$skill/SKILL.md" ] || continue
    dest="$target/$name"
    if [ -e "$dest" ] || [ -L "$dest" ]; then echo "keep  $dest (exists)"; continue; fi
    if [ "$APPLY" = 1 ]; then mkdir -p "$target"; ln -s "${skill%/}" "$dest"; echo "link  $dest"; else echo "would link $dest -> ${skill%/}"; fi
  done
done

# Agents and commands for Claude Code (generated copies; files you wrote yourself are never overwritten)
if [ "$APPLY" = 1 ]; then python3 -I "$ROOT/_tools/render-agents.py" --target claude --install
else echo "would write the roles, the ECC agents and the ECC commands (/ecc-<name>) into ~/.claude/agents and ~/.claude/commands"; fi

echo
echo "Set OPTIMIA_HOME so skills find the workspace (default: ~/Documents/Optimia):"
echo "  export OPTIMIA_HOME=\"$ROOT\""
[ "$APPLY" = 1 ] || echo "Dry run only. Run with --apply to create the links."
