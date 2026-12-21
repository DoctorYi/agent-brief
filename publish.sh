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
# IndexNow ping for the new issue + index (key file lives at the user-site root)
KEY="$(grep '^INDEXNOW_KEY=' "$ROOT/../ops/secrets.env" | cut -d= -f2- | tr -d '"')"
TODAY="$(date +%F)"
python3 - "$KEY" "$TODAY" <<'PYEOF'
import sys, json, urllib.request
key, today = sys.argv[1], sys.argv[2]
base = "https://doctoryi.github.io/agent-brief/"
urls = [base, base + "archive.html", base + today + ".html"]
body = json.dumps({"host": "doctoryi.github.io", "key": key, "keyLocation": f"https://doctoryi.github.io/{key}.txt", "urlList": urls}).encode()
try:
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body, headers={"content-type": "application/json"})
    print("indexnow", urllib.request.urlopen(req, timeout=30).status)
except Exception as e:
    print("indexnow err", e)
PYEOF
echo "== $(date -Iseconds) brief done"
