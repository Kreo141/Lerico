#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/install.sh [OPTIONS]

Install the Lerico synced lyrics daemon and one or more desktop frontends.

Options:
  --de <targets>   Comma-separated target(s): auto, cinnamon, gnome, plasma,
                   waybar, xfce, daemon-only (default: auto)
  --check-deps     Check dependencies for the selected target(s) and exit
  --skip-tests     Skip running scripts/run_tests.sh before installing
  --no-systemd     Write unit files without running systemctl --user,
                   gsettings, dbus-send, gnome-extensions, or kpackagetool6
  --dry-run        Print planned actions without modifying files or services
  -h, --help       Show this help message and exit

Environment:
  TASKBAR_LYRICS_PYTHON  Python interpreter path (default: /usr/bin/python3,
                         falling back to python3 on PATH)
EOF
}

DE_ARG="auto"
CHECK_DEPS=0
SKIP_TESTS=0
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
        --check-deps)
            CHECK_DEPS=1
            shift
            ;;
        --skip-tests)
            SKIP_TESTS=1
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

if [ -z "$PY" ]; then
    echo "ERROR: No python3 interpreter found. Set TASKBAR_LYRICS_PYTHON." >&2
    exit 1
fi
export TASKBAR_LYRICS_PYTHON="$PY"

run_cmd() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '[dry-run]'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

render_unit_file() {
    local src="$1"
    local dst="$2"
    local py_bin="$3"
    local exec_py="$py_bin"
    if [[ "$exec_py" == *" "* ]]; then
        exec_py="\"$exec_py\""
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] write $dst (ExecStart=$exec_py ...)"
        return 0
    fi
    mkdir -p "$(dirname "$dst")"
    local line
    {
        while IFS= read -r line || [ -n "$line" ]; do
            if [[ "$line" == "ExecStart=/usr/bin/python3 "* ]]; then
                printf 'ExecStart=%s %s\n' "$exec_py" "${line#ExecStart=/usr/bin/python3 }"
            else
                printf '%s\n' "$line"
            fi
        done < "$src"
    } > "$dst"
}

write_wrapper() {
    local name="$1"
    local module="$2"
    local dst="$BIN_DEST/$name"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] install executable wrapper $dst ($PY -m $module)"
        return 0
    fi
    mkdir -p "$BIN_DEST"
    {
        printf '#!/usr/bin/env bash\n'
        printf 'set -euo pipefail\n'
        printf 'DAEMON_DIR=%q\n' "$DAEMON_DEST"
        # shellcheck disable=SC2016
        printf 'export PYTHONPATH="${DAEMON_DIR}${PYTHONPATH:+:$PYTHONPATH}"\n'
        printf 'exec %q -m %s "$@"\n' "$PY" "$module"
    } > "$dst"
    chmod +x "$dst"
}

copy_tree() {
    local src="$1"
    local dst="$2"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] replace directory $dst from $src"
        return 0
    fi
    mkdir -p "$(dirname "$dst")"
    rm -rf "$dst"
    cp -r "$src" "$dst"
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
IFS=',' read -r -a RAW_TARGETS <<< "$DE_ARG"
for raw in "${RAW_TARGETS[@]}"; do
    item="${raw//[[:space:]]/}"
    case "$item" in
        auto)
            DETECTED_CSV="$(PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --detect-de)"
            IFS=',' read -r -a DETECTED_LIST <<< "$DETECTED_CSV"
            for det in "${DETECTED_LIST[@]}"; do
                det_clean="${det//[[:space:]]/}"
                if [ -n "$det_clean" ]; then
                    add_target "$det_clean"
                fi
            done
            ;;
        cinnamon|gnome|plasma|waybar|xfce|daemon-only)
            add_target "$item"
            ;;
        "")
            echo "ERROR: Empty target in --de '$DE_ARG'." >&2
            exit 2
            ;;
        *)
            echo "ERROR: Unknown desktop target '$item'. Expected auto, cinnamon, gnome, plasma, waybar, xfce, or daemon-only." >&2
            exit 2
            ;;
    esac
done

if [ "${#TARGETS[@]}" -eq 0 ]; then
    TARGETS=("daemon-only")
fi

RESOLVED_DE_CSV="$(IFS=','; echo "${TARGETS[*]}")"
echo "==> Using Python interpreter: $PY"
echo "==> Target desktop(s): $RESOLVED_DE_CSV"

DEPS_RC=0
PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --check-deps --de "$RESOLVED_DE_CSV" --python "$PY" || DEPS_RC=$?

if [ "$CHECK_DEPS" -eq 1 ]; then
    exit "$DEPS_RC"
fi

if [ "$DEPS_RC" -ne 0 ]; then
    INSTALL_HINT="$(PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --install-hint --de "$RESOLVED_DE_CSV" --python "$PY" || true)"
    echo "WARNING: Missing dependencies detected for target(s): $RESOLVED_DE_CSV" >&2
    if [ -n "$INSTALL_HINT" ]; then
        echo "WARNING: Install them with: $INSTALL_HINT" >&2
    fi
fi

if [ "$SKIP_TESTS" -eq 0 ] && [ "$DRY_RUN" -eq 0 ]; then
    echo "==> Running tests before installing..."
    bash "$REPO_ROOT/scripts/run_tests.sh"
elif [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] bash \"$REPO_ROOT/scripts/run_tests.sh\" (unless --skip-tests)"
else
    echo "==> Skipping tests (--skip-tests)."
fi

DAEMON_DEST="$HOME/.local/share/taskbar-lyrics"
BIN_DEST="$HOME/.local/bin"
SYSTEMD_DEST="$HOME/.config/systemd/user"
SERVICE_NAME="taskbar-lyrics.service"
BRIDGE_SERVICE_NAME="taskbar-lyrics-bridge.service"

echo "==> Installing Python daemon to $DAEMON_DEST..."
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] rm -rf \"$DAEMON_DEST/taskbar_lyrics\""
    echo "[dry-run] mkdir -p \"$DAEMON_DEST\""
    echo "[dry-run] cp -r \"$REPO_ROOT/daemon/taskbar_lyrics\" \"$DAEMON_DEST/\""
else
    rm -rf "$DAEMON_DEST/taskbar_lyrics"
    mkdir -p "$DAEMON_DEST"
    cp -r "$REPO_ROOT/daemon/taskbar_lyrics" "$DAEMON_DEST/"
    if [ -f "$REPO_ROOT/README.md" ]; then
        cp "$REPO_ROOT/README.md" "$DAEMON_DEST/"
    fi
    find "$DAEMON_DEST" -type d -name "__pycache__" -exec rm -rf {} +
fi

echo "==> Installing launcher wrappers to $BIN_DEST..."
write_wrapper "lerico-bridge" "taskbar_lyrics.bridge"
write_wrapper "lerico-focus" "taskbar_lyrics.focus_window"
write_wrapper "lerico-waybar" "taskbar_lyrics.waybar"
write_wrapper "lerico-xfce-genmon" "taskbar_lyrics.xfce"

echo "==> Writing systemd user unit $SYSTEMD_DEST/$SERVICE_NAME..."
render_unit_file "$REPO_ROOT/systemd/$SERVICE_NAME" "$SYSTEMD_DEST/$SERVICE_NAME" "$PY"

INSTALL_CINNAMON=0
INSTALL_GNOME=0
INSTALL_PLASMA=0
INSTALL_WAYBAR=0
INSTALL_XFCE=0
for target in "${TARGETS[@]}"; do
    case "$target" in
        cinnamon) INSTALL_CINNAMON=1 ;;
        gnome) INSTALL_GNOME=1 ;;
        plasma) INSTALL_PLASMA=1 ;;
        waybar) INSTALL_WAYBAR=1 ;;
        xfce) INSTALL_XFCE=1 ;;
        daemon-only) ;;
    esac
done

if [ "$INSTALL_CINNAMON" -eq 1 ]; then
    APPLET_DEST="$HOME/.local/share/cinnamon/applets/taskbar-lyrics@local"
    echo "==> Installing Cinnamon applet to $APPLET_DEST..."
    copy_tree "$REPO_ROOT/applet/taskbar-lyrics@local" "$APPLET_DEST"
fi

if [ "$INSTALL_GNOME" -eq 1 ]; then
    GNOME_UUID="taskbar-lyrics@lerico.local"
    GNOME_SRC="$REPO_ROOT/frontends/gnome/$GNOME_UUID"
    GNOME_DEST="$HOME/.local/share/gnome-shell/extensions/$GNOME_UUID"
    echo "==> Installing GNOME Shell extension to $GNOME_DEST..."
    copy_tree "$GNOME_SRC" "$GNOME_DEST"
    if [ -d "$GNOME_SRC/schemas" ]; then
        if command -v glib-compile-schemas >/dev/null 2>&1; then
            run_cmd glib-compile-schemas "$GNOME_DEST/schemas"
        else
            echo "WARNING: glib-compile-schemas not found; compile $GNOME_DEST/schemas before enabling the GNOME extension." >&2
        fi
    fi
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v gnome-extensions >/dev/null 2>&1; then
        run_cmd gnome-extensions enable "$GNOME_UUID" || true
    else
        echo "==> Skipping gnome-extensions enable (missing tool or --no-systemd)."
    fi
    echo "    Note: On Wayland, log out and back in to load a newly installed GNOME extension. On X11, press Alt+F2, type 'r', and press Enter."
fi

if [ "$INSTALL_PLASMA" -eq 1 ]; then
    PLASMA_ID="org.taskbarlyrics.plasma"
    PLASMA_SRC="$REPO_ROOT/frontends/plasma/$PLASMA_ID"
    PLASMA_DEST="$HOME/.local/share/plasma/plasmoids/$PLASMA_ID"
    echo "==> Installing KDE Plasma 6 plasmoid ($PLASMA_ID)..."
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v kpackagetool6 >/dev/null 2>&1; then
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[dry-run] kpackagetool6 --type Plasma/Applet --upgrade/--install \"$PLASMA_SRC\""
        elif kpackagetool6 --type Plasma/Applet --show "$PLASMA_ID" >/dev/null 2>&1; then
            kpackagetool6 --type Plasma/Applet --upgrade "$PLASMA_SRC"
        else
            kpackagetool6 --type Plasma/Applet --install "$PLASMA_SRC"
        fi
    else
        copy_tree "$PLASMA_SRC" "$PLASMA_DEST"
    fi
    echo "==> Writing systemd user unit $SYSTEMD_DEST/$BRIDGE_SERVICE_NAME..."
    render_unit_file "$REPO_ROOT/systemd/$BRIDGE_SERVICE_NAME" "$SYSTEMD_DEST/$BRIDGE_SERVICE_NAME" "$PY"
    echo "    Add the widget: Right-click your Plasma panel -> Add or Manage Widgets -> search 'Lerico — Taskbar Lyrics'."
fi

if [ "$INSTALL_WAYBAR" -eq 1 ]; then
    WAYBAR_SRC="$REPO_ROOT/frontends/waybar"
    WAYBAR_DEST="$DAEMON_DEST/frontends/waybar"
    echo "==> Installing Waybar snippet and stylesheet to $WAYBAR_DEST..."
    copy_tree "$WAYBAR_SRC" "$WAYBAR_DEST"
    cat <<EOF
    Your ~/.config/waybar/config was not modified. To enable Lerico in Waybar:
      1. In your Waybar config JSON/JSONC, add:
           "include": ["$WAYBAR_DEST/config.jsonc"],
         and place "custom/lerico" in "modules-center" or "modules-right".
      2. In ~/.config/waybar/style.css, add:
           @import url("$WAYBAR_DEST/style.css");
      3. Ensure "$BIN_DEST" is on PATH (or set "exec": "$BIN_DEST/lerico-waybar").
EOF
fi

if [ "$INSTALL_XFCE" -eq 1 ]; then
    XFCE_SRC="$REPO_ROOT/frontends/xfce/lerico-xfce-genmon.sh"
    XFCE_DEST="$BIN_DEST/lerico-xfce-genmon.sh"
    echo "==> Installing XFCE GenMon script to $XFCE_DEST..."
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] cp \"$XFCE_SRC\" \"$XFCE_DEST\" && chmod +x \"$XFCE_DEST\""
    else
        mkdir -p "$BIN_DEST"
        cp "$XFCE_SRC" "$XFCE_DEST"
        chmod +x "$XFCE_DEST"
    fi
    cat <<EOF
    To enable Lerico in XFCE:
      1. Right-click your panel -> Panel -> Add New Items... -> Generic Monitor (xfce4-genmon-plugin).
      2. In Properties:
           Command: $XFCE_DEST
           Label:   (unchecked)
           Period:  1 (or 0.5) seconds
      3. Click the lyric in the panel to open the standalone Focus window.
EOF
fi

if [ "$NO_SYSTEMD" -eq 0 ]; then
    if command -v systemctl >/dev/null 2>&1; then
        echo "==> Enabling and starting systemd user service(s)..."
        run_cmd systemctl --user daemon-reload
        run_cmd systemctl --user enable "$SERVICE_NAME"
        run_cmd systemctl --user restart "$SERVICE_NAME"
        if [ "$INSTALL_PLASMA" -eq 1 ]; then
            run_cmd systemctl --user enable "$BRIDGE_SERVICE_NAME"
            run_cmd systemctl --user restart "$BRIDGE_SERVICE_NAME"
        fi
    else
        echo "WARNING: systemctl not found; skipping service activation." >&2
    fi
else
    echo "==> Skipping systemctl --user commands (--no-systemd)."
fi

if [ "$INSTALL_CINNAMON" -eq 1 ]; then
    if [ "$NO_SYSTEMD" -eq 0 ] && command -v gsettings >/dev/null 2>&1; then
        WAS_REGISTERED=0
        if [ "$DRY_RUN" -eq 0 ]; then
            if gsettings get org.cinnamon enabled-applets 2>/dev/null | grep -q "taskbar-lyrics@local"; then
                WAS_REGISTERED=1
            fi
        fi
        echo "==> Registering Cinnamon applet..."
        run_cmd "$PY" "$REPO_ROOT/scripts/register_applet.py"
        if [ "$WAS_REGISTERED" -eq 1 ] && command -v dbus-send >/dev/null 2>&1; then
            echo "==> Reloading already-registered Cinnamon applet..."
            run_cmd dbus-send --session --dest=org.Cinnamon --type=method_call --print-reply \
                /org/Cinnamon org.Cinnamon.ReloadXlet \
                string:taskbar-lyrics@local string:APPLET || true
        fi
    else
        echo "==> Skipping Cinnamon applet registration (gsettings missing or --no-systemd)."
    fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "==> Dry run complete. No files or services were modified."
elif [ "$NO_SYSTEMD" -eq 0 ] && command -v systemctl >/dev/null 2>&1; then
    echo "==> Install complete. Service status:"
    systemctl --user is-active "$SERVICE_NAME" || true
    if [ "$INSTALL_PLASMA" -eq 1 ]; then
        systemctl --user is-active "$BRIDGE_SERVICE_NAME" || true
    fi
else
    echo "==> Install complete (systemd activation skipped)."
fi
