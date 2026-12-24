#!/usr/bin/env bash
set -euo pipefail

if command -v lerico-xfce-genmon >/dev/null 2>&1; then
    exec lerico-xfce-genmon "$@"
fi

PY="${TASKBAR_LYRICS_PYTHON:-/usr/bin/python3}"
PYTHONPATH="${HOME}/.local/share/taskbar-lyrics${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
exec "$PY" -m taskbar_lyrics.xfce "$@"
