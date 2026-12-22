#!/usr/bin/env bash
# Start Asset Studio without a container. Options: --lan  --port N  --no-browser  --reset-password NAME
cd "$(dirname "$0")"
[ -x native/venv/bin/python ] || { echo "Not installed yet: run ./install.sh first."; exit 1; }
exec native/venv/bin/python scripts/native.py start "$@"
