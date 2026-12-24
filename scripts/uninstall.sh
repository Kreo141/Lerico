#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/uninstall.sh [OPTIONS]

Remove the Lerico daemon and/or desktop frontends while preserving
~/.cache/taskbar-lyrics/ and ~/.config/taskbar-lyrics/config.json.

Options:
  --de <targets>   Comma-separated target(s): all, auto, cinnamon, gnome,
                   plasma, waybar, xfce, daemon-only (default: all)
  --no-systemd     Skip systemctl --user, gsettings, gnome-extensions, and
                   kpackagetool6 calls
  --dry-run        Print planned actions without removing files or services
  -h, --help       Show this help message and exit
EOF
}

DE_ARG="all"
NO_SYSTEMD=0
DRY_RUN=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --de)
            if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
                echo "ERROR: --de requires a target value." >&2
                exit 2
            fi
            DE_ARG="$2"
            shift 2
            ;;
        --de=*)
            DE_ARG="${1#--de=}"
            if [ -z "$DE_ARG" ]; then
                echo "ERROR: --de requires a non-empty target value." >&2
                exit 2
            fi
            shift
            ;;
        --no-systemd)
            NO_SYSTEMD=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [ -n "${TASKBAR_LYRICS_PYTHON:-}" ]; then
    PY="$TASKBAR_LYRICS_PYTHON"
elif [ -x /usr/bin/python3 ]; then
    PY="/usr/bin/python3"
else
    PY="$(command -v python3 || true)"
fi

run_cmd() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '[dry-run]'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

rm_path() {
    local target="$1"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] rm -rf \"$target\""
    else
        rm -rf "$target"
    fi
}

add_target() {
    local item="$1"
    local existing
    for existing in "${TARGETS[@]+"${TARGETS[@]}"}"; do
        if [ "$existing" = "$item" ]; then
            return 0
        fi
    done
    TARGETS+=("$item")
}

TARGETS=()
REMOVE_ALL=0
REMOVE_DAEMON=0
IFS=',' read -r -a RAW_TARGETS <<< "$DE_ARG"
for raw in "${RAW_TARGETS[@]}"; do
    item="${raw//[[:space:]]/}"
    case "$item" in
        all)
            REMOVE_ALL=1
            REMOVE_DAEMON=1
            for t in cinnamon gnome plasma waybar xfce daemon-only; do
                add_target "$t"
            done
            ;;
        auto)
            if [ -n "$PY" ]; then
                DETECTED_CSV="$(PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --detect-de)"
                IFS=',' read -r -a DETECTED_LIST <<< "$DETECTED_CSV"
                for det in "${DETECTED_LIST[@]}"; do
                    det_clean="${det//[[:space:]]/}"
                    if [ -n "$det_clean" ]; then
                        add_target "$det_clean"
                        if [ "$det_clean" = "daemon-only" ]; then
                            REMOVE_DAEMON=1
                        fi
                    fi
                done
            else
                echo "ERROR: Cannot resolve --de auto without python3." >&2
                exit 1
            fi
            ;;
        daemon-only)
            REMOVE_DAEMON=1
            add_target "$item"
            ;;
        cinnamon|gnome|plasma|waybar|xfce)
            add_target "$item"
            ;;
        "")
            echo "ERROR: Empty target in --de '$DE_ARG'." >&2
            exit 2
            ;;
        *)
            echo "ERROR: Unknown desktop target '$item'. Expected all, auto, cinnamon, gnome, plasma, waybar, xfce, or daemon-only." >&2
            exit 2
            ;;
    esac
done

DAEMON_DEST="$HOME/.local/share/taskbar-lyrics"
BIN_DEST="$HOME/.local/bin"
SYSTEMD_DEST="$HOME/.config/systemd/user"
SERVICE_NAME="taskbar-lyrics.service"
BRIDGE_SERVICE_NAME="taskbar-lyrics-bridge.service"
APPLET_DEST="$HOME/.local/share/cinnamon/applets/taskbar-lyrics@local"
GNOME_UUID="taskbar-lyrics@lerico.local"
GNOME_DEST="$HOME/.local/share/gnome-shell/extensions/$GNOME_UUID"
PLASMA_ID="org.taskbarlyrics.plasma"
PLASMA_DEST="$HOME/.local/share/plasma/plasmoids/$PLASMA_ID"

REMOVE_CINNAMON=0
REMOVE_GNOME=0
REMOVE_PLASMA=0
REMOVE_WAYBAR=0
REMOVE_XFCE=0
for target in "${TARGETS[@]}"; do
    case "$target" in
        cinnamon) REMOVE_CINNAMON=1 ;;
        gnome) REMOVE_GNOME=1 ;;
        plasma) REMOVE_PLASMA=1 ;;
        waybar) REMOVE_WAYBAR=1 ;;
        xfce) REMOVE_XFCE=1 ;;
    esac
done

stop_disable_service() {
    local svc="$1"
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v systemctl >/dev/null 2>&1; then
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] systemctl --user stop \"$svc\" && systemctl --user disable \"$svc\""
        else
            systemctl --user stop "$svc" 2>/dev/null || true
            systemctl --user disable "$svc" 2>/dev/null || true
        fi
    fi
    rm_path "$SYSTEMD_DEST/$svc"
}

if [ "$REMOVE_PLASMA" -eq 1 ] || [ "$REMOVE_ALL" -eq 1 ] || [ "$REMOVE_DAEMON" -eq 1 ]; then
    echo "==> Stopping and removing bridge systemd user service..."
    stop_disable_service "$BRIDGE_SERVICE_NAME"
fi

if [ "$REMOVE_DAEMON" -eq 1 ]; then
    echo "==> Stopping and removing daemon systemd user service..."
    stop_disable_service "$SERVICE_NAME"
fi

if [ "$NO_SYSTEMD" -eq 0 ] && command -v systemctl >/dev/null 2>&1; then
    if [ "$REMOVE_DAEMON" -eq 1 ] || [ "$REMOVE_PLASMA" -eq 1 ]; then
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] systemctl --user daemon-reload"
        else
            systemctl --user daemon-reload || true
        fi
    fi
fi

if [ "$REMOVE_CINNAMON" -eq 1 ]; then
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v gsettings >/dev/null 2>&1 && [ -n "$PY" ]; then
        echo "==> Unregistering Cinnamon applet..."
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] \"$PY\" \"$REPO_ROOT/scripts/register_applet.py\" --remove"
        else
            "$PY" "$REPO_ROOT/scripts/register_applet.py" --remove || true
        fi
    else
        echo "==> Skipping Cinnamon applet unregistration (gsettings/python missing or --no-systemd)."
    fi
    echo "==> Removing Cinnamon applet files..."
    rm_path "$APPLET_DEST"
fi

if [ "$REMOVE_GNOME" -eq 1 ]; then
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v gnome-extensions >/dev/null 2>&1; then
        echo "==> Disabling GNOME Shell extension..."
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] gnome-extensions disable \"$GNOME_UUID\""
        else
            gnome-extensions disable "$GNOME_UUID" 2>/dev/null || true
        fi
    fi
    echo "==> Removing GNOME Shell extension files..."
    rm_path "$GNOME_DEST"
fi

if [ "$REMOVE_PLASMA" -eq 1 ]; then
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v kpackagetool6 >/dev/null 2>&1; then
        echo "==> Removing KDE Plasma 6 plasmoid via kpackagetool6..."
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] kpackagetool6 --type Plasma/Applet --remove \"$PLASMA_ID\""
        else
            kpackagetool6 --type Plasma/Applet --remove "$PLASMA_ID" 2>/dev/null || true
        fi
    fi
    echo "==> Removing Plasma plasmoid directory (if present)..."
    rm_path "$PLASMA_DEST"
fi

if [ "$REMOVE_WAYBAR" -eq 1 ]; then
    echo "==> Removing Waybar snippet files..."
    rm_path "$DAEMON_DEST/frontends/waybar"
fi

if [ "$REMOVE_XFCE" -eq 1 ]; then
    echo "==> Removing XFCE GenMon script..."
    rm_path "$BIN_DEST/lerico-xfce-genmon.sh"
fi

if [ "$REMOVE_DAEMON" -eq 1 ]; then
    echo "==> Removing launcher wrappers..."
    rm_path "$BIN_DEST/lerico-bridge"
    rm_path "$BIN_DEST/lerico-focus"
    rm_path "$BIN_DEST/lerico-waybar"
    rm_path "$BIN_DEST/lerico-xfce-genmon"
    echo "==> Removing installed daemon files (keeping ~/.cache/taskbar-lyrics and ~/.config/taskbar-lyrics/config.json)..."
    rm_path "$DAEMON_DEST"
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "==> Dry run complete. No files or services were removed."
else
    echo "==> Uninstall complete."
fi
