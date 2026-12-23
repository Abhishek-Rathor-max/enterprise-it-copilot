#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if ! .venv/bin/python -c 'import fastapi, uvicorn, python_multipart'; then
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python run.py
