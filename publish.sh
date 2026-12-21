#!/usr/bin/env bash
# Daily Agent Brief run: fetch -> AI edit -> render -> commit -> push
set -uo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG="$ROOT/data/publish.log"
mkdir -p "$ROOT/data"
exec >>"$LOG" 2>&1
echo "== $(date -Iseconds) brief start"
set -a; . "$HOME/.cloudflare/full-token.env"; set +a
cd "$ROOT"
python3 brief.py || { echo "brief failed"; exit 1; }
git add -A
if git diff --cached --quiet; then echo "no changes"; exit 0; fi
git -c user.email="yimaster2026@users.noreply.github.com" -c user.name="DoctorYi" commit -qm "brief: $(date +%F)"
git push -q origin HEAD || { echo "push failed"; exit 1; }
echo "== $(date -Iseconds) brief done"
