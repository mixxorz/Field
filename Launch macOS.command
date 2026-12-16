#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then python3.12 -m venv .venv; fi
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
exec .venv/bin/python field.py "$@"
