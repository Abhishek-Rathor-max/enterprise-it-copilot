#!/bin/zsh
set -eu
cd "$(dirname "$0")"
echo "Sending the sample knowledge base to Gemini and saving the vectors on this Mac."
.venv/bin/python ingest_sample_kb.py --local
