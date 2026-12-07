#!/bin/sh
# baut site/ und veroeffentlicht den Inhalt auf dem Branch "pages"
set -e
nice python impfliste.py "$@"
dir=$(mktemp -d)
git fetch origin pages 2>/dev/null || true
if git rev-parse --verify -q pages >/dev/null || git rev-parse --verify -q origin/pages >/dev/null; then
  git worktree add "$dir" pages
else
  git worktree add --orphan -b pages "$dir"
fi
cp site/index.html site/data.json "$dir"/
touch "$dir/.nojekyll"
git -C "$dir" add -A
git -C "$dir" commit -q -m "Update $(date +%F)" || echo "keine Aenderungen"
git -C "$dir" push origin pages
git worktree remove "$dir"
