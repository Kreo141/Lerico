#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PY="${TASKBAR_LYRICS_PYTHON:-/usr/bin/python3}"

DAEMON_DEST="$HOME/.local/share/taskbar-lyrics"
APPLET_DEST="$HOME/.local/share/cinnamon/applets/taskbar-lyrics@local"
SYSTEMD_FILE="$HOME/.config/systemd/user/taskbar-lyrics.service"
SERVICE_NAME="taskbar-lyrics.service"

echo "==> Stopping and disabling systemd user service..."
systemctl --user stop "$SERVICE_NAME" 2>/dev/null || true
systemctl --user disable "$SERVICE_NAME" 2>/dev/null || true
rm -f "$SYSTEMD_FILE"
systemctl --user daemon-reload || true

echo "==> Unregistering Cinnamon applet..."
"$PY" "$REPO_ROOT/scripts/register_applet.py" --remove || true

echo "==> Removing installed daemon and applet files (keeping ~/.cache/taskbar-lyrics)..."
rm -rf "$DAEMON_DEST"
rm -rf "$APPLET_DEST"

echo "==> Uninstall complete."
