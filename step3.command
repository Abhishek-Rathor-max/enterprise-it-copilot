#!/bin/zsh
set -eu
cd "$(dirname "$0")"
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -c 'from qdrant_client import QdrantClient'
.venv/bin/python -m unittest discover -s tests -v
echo "Gemini will receive the fictional sample text. Qdrant will save vectors locally."
.venv/bin/python ingest_sample_kb.py
