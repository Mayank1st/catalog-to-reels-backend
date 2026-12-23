#!/usr/bin/env bash
# ./run.sh       sets everything up, then starts the API and the web app (its own repo, next to this one). Ctrl+C stops both.
# ./run.sh api   starts only the API, for example after it crashed.
set -euo pipefail
cd "$(dirname "$0")"
HERE=$PWD

stop() { echo "run.sh: $1" >&2; exit 1; }

PYTHON=$(command -v python3.13 || true)
[ -n "$PYTHON" ] || stop "Python 3.13 is needed (macOS: brew install python@3.13)"
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || stop "ffmpeg is needed (macOS: brew install ffmpeg)"
[ -f .env ] || { cp .env.example .env; echo "Made .env from .env.example, in fake AI mode."; }

setting() { local v="${!1:-}"; [ -n "$v" ] || v=$(sed -n "s/^$1=//p" .env | tail -1); echo "${v:-$2}"; }
API_PORT=$(setting API_PORT 8000)
WEB_PORT=$(setting WEB_PORT 3000)
WEB=../catalog-to-reels-frontend
export API_PORT API_URL="http://127.0.0.1:$API_PORT" NEXT_TELEMETRY_DISABLED=1

[ -d .venv ] || "$PYTHON" -m venv .venv
cmp -s requirements.txt .venv/installed.txt || { .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt; cp requirements.txt .venv/installed.txt; }
.venv/bin/python scripts/setup_models.py

free() { .venv/bin/python -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", int(sys.argv[1])))' "$1" 2>/dev/null || stop "port $1 is in use. Set $2 in .env"; }
api() { exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port "$API_PORT" --no-access-log; }
free "$API_PORT" API_PORT
if [ "${1:-}" = api ]; then api; fi

command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 22 ] || stop "Node 22 or newer is needed"
free "$WEB_PORT" WEB_PORT
if [ ! -e "$WEB" ]; then
  REPO=$(setting FRONTEND_REPO "")
  [ -n "$REPO" ] || stop "the web app is not at $WEB. Put its address in FRONTEND_REPO in .env"
  echo "Getting the web app from $REPO"
  GIT_TERMINAL_PROMPT=0 git clone -q "$REPO" "$WEB" || stop "could not clone the web app from $REPO. Check the address and your connection, or put the folder at $WEB yourself"
fi
[ -f "$WEB/package.json" ] || stop "$WEB does not hold the web app. Delete that folder and run this again"
cd "$WEB"
[ -d node_modules ] && [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-fund --no-audit
# Build again only when a source file or the API port changed
if [ "$(cat .next/built-for 2>/dev/null)" != "$API_PORT" ] || [ -n "$(find app components lib public next.config.ts package-lock.json -newer .next/built-for -print -quit)" ]; then
  npm run build
  echo "$API_PORT" > .next/built-for
fi
cd "$HERE"

(api) &
API_PID=$! WEB_PID=
finish() { trap - EXIT INT TERM; kill $API_PID $WEB_PID 2>/dev/null || true; wait; }
trap finish EXIT
trap 'exit 130' INT TERM
until curl -s -o /dev/null "http://127.0.0.1:$API_PORT/api/me"; do
  kill -0 $API_PID 2>/dev/null || stop "the API did not start"
  sleep 0.3
done
echo "Open http://localhost:$WEB_PORT"
cd "$WEB"
# The web app outlives an API crash; when the web app ends, everything stops.
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port "$WEB_PORT" &
WEB_PID=$!
wait $WEB_PID
