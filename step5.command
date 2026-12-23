#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if ! .venv/bin/python -c 'from langgraph.graph import StateGraph' 2>/dev/null; then
    .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python ask.py --agent "$@"
