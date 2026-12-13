#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PY="${TASKBAR_LYRICS_PYTHON:-/usr/bin/python3}"
export TASKBAR_LYRICS_PYTHON="$PY"

DAEMON_DEST="$HOME/.local/share/taskbar-lyrics"
APPLET_DEST="$HOME/.local/share/cinnamon/applets/taskbar-lyrics@local"
SYSTEMD_DEST="$HOME/.config/systemd/user"
SERVICE_NAME="taskbar-lyrics.service"

echo "==> Running unit & syntax tests before installing..."
bash "$REPO_ROOT/scripts/run_tests.sh"

echo "==> Installing Python daemon to $DAEMON_DEST..."
rm -rf "$DAEMON_DEST/taskbar_lyrics"
mkdir -p "$DAEMON_DEST"
cp -r "$REPO_ROOT/daemon/taskbar_lyrics" "$DAEMON_DEST/"
if [ -f "$REPO_ROOT/README.md" ]; then
    cp "$REPO_ROOT/README.md" "$DAEMON_DEST/"
fi
find "$DAEMON_DEST" -type d -name "__pycache__" -exec rm -rf {} +

echo "==> Installing Cinnamon applet to $APPLET_DEST..."
mkdir -p "$HOME/.local/share/cinnamon/applets"
rm -rf "$APPLET_DEST"
cp -r "$REPO_ROOT/applet/taskbar-lyrics@local" "$APPLET_DEST"

echo "==> Installing and starting systemd user service..."
mkdir -p "$SYSTEMD_DEST"
cp "$REPO_ROOT/systemd/$SERVICE_NAME" "$SYSTEMD_DEST/$SERVICE_NAME"
systemctl --user daemon-reload
systemctl --user enable "$SERVICE_NAME"
systemctl --user restart "$SERVICE_NAME"

WAS_REGISTERED=0
if gsettings get org.cinnamon enabled-applets | grep -q "taskbar-lyrics@local"; then
    WAS_REGISTERED=1
fi

echo "==> Registering Cinnamon applet..."
"$PY" "$REPO_ROOT/scripts/register_applet.py"

if [ "$WAS_REGISTERED" -eq 1 ]; then
    echo "==> Reloading already-registered Cinnamon applet..."
    dbus-send --session --dest=org.Cinnamon --type=method_call --print-reply \
        /org/Cinnamon org.Cinnamon.ReloadXlet \
        string:taskbar-lyrics@local string:APPLET || true
fi

echo "==> Install complete. Service status:"
systemctl --user is-active "$SERVICE_NAME"
