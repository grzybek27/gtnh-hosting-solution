#!/usr/bin/env bash
# Static check for the panel demo (site/demo/mock.js):
#   1. every /api/… path the panel HTML calls or links to has a mock route  → error if missing
#   2. every route the panel server (src/gtnh-web) defines has a mock route  → warning if missing
# A path counts as mocked when mock.js contains it followed by a closing quote, e.g. "GET /api/status".
# Usage: tools/check-demo.sh [panel.html] [gtnh-web] [mock.js]
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
html=${1:-$root/src/gtnh-web.html}
server=${2:-$root/src/gtnh-web}
mock=${3:-$root/site/demo/mock.js}
for f in "$html" "$server" "$mock"; do [ -f "$f" ] || { echo "check-demo: missing $f" >&2; exit 2; }; done

mocked() { grep -qF -- "$1\"" "$mock"; }

# 1) paths in the panel: "/api/x", `/api/x?…${…}`, href="/api/x?…"; the query string is cut off
panel_paths=$(grep -oE '["`]/(api|client)/[A-Za-z0-9_/.-]+' "$html" | cut -c2- | sed 's#/*$##' | sort -u)
missing=0
for p in $panel_paths; do
  if mocked "$p"; then echo "ok       $p"; else echo "MISSING  $p  (called by the panel, no mock route)"; missing=$((missing + 1)); fi
done

# 2) server routes: def api_<method>_<path with _ for />, plus the special routes handled before auth
server_paths=$( { grep -oE 'def api_(get|post|put)_[a-z0-9_]+' "$server" | sed -E 's#def api_(get|post|put)_#/api/#; s#_#/#g'
                  grep -oE 'path == "/api/[a-z/]+"' "$server" | grep -oE '/api/[a-z/]+'; } | sort -u)
warn=0
for p in $server_paths; do
  mocked "$p" || { echo "warning  $p  (server route without a mock; the demo answers {} for it)"; warn=$((warn + 1)); }
done

echo "check-demo: $(echo "$panel_paths" | wc -w) panel paths, $missing missing; $(echo "$server_paths" | wc -w) server routes, $warn without a mock"
[ "$missing" -eq 0 ]
