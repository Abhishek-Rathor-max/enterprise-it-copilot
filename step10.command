#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [[ -x /Applications/Docker.app/Contents/Resources/bin/docker ]]; then
  export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
fi
if ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "Start Docker Desktop with Docker Compose and run this launcher again."
  exit 1
fi
if [[ -z "${GEMINI_API_KEY:-}" ]] && ! docker compose config --quiet >/dev/null 2>&1; then
  read -rs 'GEMINI_API_KEY?Gemini API key (hidden): '
  echo
  export GEMINI_API_KEY
fi
echo "The first start sends the fictional sample passages to Gemini."
echo "Open http://127.0.0.1:8010 when the server is ready. Press Control-C to stop."
exec docker compose up --build
