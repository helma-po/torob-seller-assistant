#!/bin/bash
cd "$(dirname "$0")" || exit 1
python3 -m webbrowser http://127.0.0.1:8765/ &
exec python3 app.py "$@"
