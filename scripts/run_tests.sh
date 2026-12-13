#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PY="${TASKBAR_LYRICS_PYTHON:-/usr/bin/python3}"
echo "==> Using Python interpreter: $PY"
"$PY" -c "import dbus, yaml, gi, PIL" || {
    echo "ERROR: $PY lacks required system packages (python3-dbus, python3-yaml, python3-gi, python3-pil)" >&2
    exit 1
}

RUN_LIVE=0
for arg in "$@"; do
    case "$arg" in
        --live) RUN_LIVE=1 ;;
        *) echo "Unknown argument: $arg" >&2; exit 2 ;;
    esac
done

echo "==> Running Python unit tests..."
PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m unittest discover -s tests -t . -v

echo "==> Running Cinnamon JS syntax check..."
cjs "$REPO_ROOT/tests/js/check_syntax.js"

echo "==> Running Cinnamon highlight math & markup tests..."
cjs "$REPO_ROOT/tests/js/test_highlight.js"

echo "==> Running Cinnamon hover & overlay positioning tests..."
cjs "$REPO_ROOT/tests/js/test_hover_logic.js"

echo "==> Running D-Bus daemon + mock MPRIS integration test..."
dbus-run-session -- env TASKBAR_LYRICS_DBUS_TEST=1 PYTHONPATH="$REPO_ROOT/daemon" \
    "$PY" -m unittest tests.integration.test_daemon_ipc -v

if [ "$RUN_LIVE" -eq 1 ]; then
    echo "==> Running live provider tests..."
    TASKBAR_LYRICS_LIVE=1 PYTHONPATH="$REPO_ROOT/daemon" \
        "$PY" -m unittest tests.live.test_live_providers -v
fi

echo "==> All requested tests passed."
