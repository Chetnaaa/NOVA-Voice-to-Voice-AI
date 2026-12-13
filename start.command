#!/bin/bash
set -eu
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
opts=()
if [[ -f .env ]]; then opts+=(--env-file .env); fi
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8000 ${opts[@]+"${opts[@]}"}
