#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
if ! docker info >/dev/null 2>&1; then
  echo "Start Docker Desktop, then retry."
  exit 1
fi
echo "This saves both keys in your local .env, enables web fallback and runs a live sample query."
.venv/bin/python setup_keys.py
unset GEMINI_API_KEY TAVILY_API_KEY ENABLE_WEB
docker compose --env-file .env config --quiet
docker compose --env-file .env up --build --detach --wait --wait-timeout 240
echo "Docker is ready at http://127.0.0.1:8010"
.venv/bin/python check_web.py
