#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

usage() {
    cat <<'EOF'
Usage: scripts/run_tests.sh [--live] [--strict]

Run Lerico unit, cross-frontend JS, schema, QML, shell, and IPC test suites.

Options:
  --live    Also run live HTTP lyrics provider tests
  --strict  Fail instead of skipping when optional test runners/packages are missing
  -h, --help  Show this help message and exit
EOF
}

RUN_LIVE=0
STRICT=0
for arg in "$@"; do
    case "$arg" in
        --live) RUN_LIVE=1 ;;
        --strict) STRICT=1 ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown argument: $arg" >&2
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

echo "==> Using Python interpreter: $PY"
if ! "$PY" -c "import dbus, yaml, gi" 2>/dev/null; then
    HINT="$(PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --install-hint --python "$PY" 2>/dev/null || true)"
    echo "ERROR: $PY lacks core Python packages (dbus, yaml, gi)." >&2
    if [ -n "$HINT" ]; then
        echo "Install them with: $HINT" >&2
    fi
    exit 1
fi

SKIPPED=0
skip_or_fail() {
    local msg="$1"
    if [ "$STRICT" -eq 1 ]; then
        echo "[FAIL] (--strict) $msg" >&2
        exit 1
    fi
    echo "[SKIP] $msg"
    SKIPPED=$((SKIPPED + 1))
}

HAS_PIL=0
if "$PY" -c "import PIL" 2>/dev/null; then
    HAS_PIL=1
else
    HINT="$(PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m taskbar_lyrics.distro --install-hint --python "$PY" 2>/dev/null || true)"
    echo "[WARN] Pillow (PIL) not installed in $PY; art tests self-skip and test_daemon_ipc will be skipped."
    if [ -n "$HINT" ]; then
        echo "       Install hint: $HINT"
    fi
fi

echo "==> Running Python unit tests..."
PYTHONPATH="$REPO_ROOT/daemon" "$PY" -m unittest discover -s tests -t . -v

if command -v node >/dev/null 2>&1; then
    if [ -f "$REPO_ROOT/tests/js/test_all_frontends.mjs" ]; then
        echo "==> Running Node cross-frontend JS syntax & math parity tests..."
        node "$REPO_ROOT/tests/js/test_all_frontends.mjs"
    else
        skip_or_fail "tests/js/test_all_frontends.mjs not found"
    fi
else
    skip_or_fail "node not found; skipping cross-frontend JS syntax & math parity tests"
fi

if command -v cjs >/dev/null 2>&1; then
    echo "==> Running Cinnamon JS syntax check..."
    cjs "$REPO_ROOT/tests/js/check_syntax.js"

    echo "==> Running Cinnamon highlight math & markup tests..."
    cjs "$REPO_ROOT/tests/js/test_highlight.js"

    echo "==> Running Cinnamon hover & overlay positioning tests..."
    cjs "$REPO_ROOT/tests/js/test_hover_logic.js"
else
    skip_or_fail "cjs not found; skipping Cinnamon JS tests"
fi

if command -v gjs >/dev/null 2>&1; then
    if [ -f "$REPO_ROOT/tests/js/test_gnome_gjs.js" ]; then
        echo "==> Running GNOME gjs ESM tests..."
        gjs -m "$REPO_ROOT/tests/js/test_gnome_gjs.js"
    else
        skip_or_fail "tests/js/test_gnome_gjs.js not found"
    fi
else
    skip_or_fail "gjs not found; skipping GNOME gjs ESM tests"
fi

GNOME_SCHEMAS="$REPO_ROOT/frontends/gnome/taskbar-lyrics@lerico.local/schemas"
if command -v glib-compile-schemas >/dev/null 2>&1; then
    if [ -d "$GNOME_SCHEMAS" ]; then
        echo "==> Checking GNOME GSettings schema..."
        glib-compile-schemas --strict --dry-run "$GNOME_SCHEMAS"
    else
        skip_or_fail "GNOME schemas directory not found"
    fi
else
    skip_or_fail "glib-compile-schemas not found; skipping GNOME GSettings schema check"
fi

QMLLINT_BIN=""
for candidate in qmllint-qt6 qmllint6 qmllint /usr/lib/qt6/bin/qmllint /usr/lib64/qt6/bin/qmllint; do
    if command -v "$candidate" >/dev/null 2>&1; then
        QMLLINT_BIN="$(command -v "$candidate")"
        break
    fi
done
has_plasma_qml() {
    local qml_dir
    if command -v qtpaths6 >/dev/null 2>&1; then
        qml_dir="$(qtpaths6 --query QT_INSTALL_QML 2>/dev/null || true)"
        if [ -n "$qml_dir" ] && [ -d "$qml_dir/org/kde/plasma/plasmoid" ]; then
            return 0
        fi
    fi
    for qml_dir in /usr/lib/x86_64-linux-gnu/qt6/qml /usr/lib/aarch64-linux-gnu/qt6/qml /usr/lib/qt6/qml /usr/lib64/qt6/qml /usr/share/qt6/qml; do
        if [ -d "$qml_dir/org/kde/plasma/plasmoid" ]; then
            return 0
        fi
    done
    return 1
}
if [ -n "$QMLLINT_BIN" ]; then
    QML_FILES=()
    while IFS= read -r -d '' qml_file; do
        QML_FILES+=("$qml_file")
    done < <(find "$REPO_ROOT/frontends/plasma" -name '*.qml' -print0 2>/dev/null || true)
    if [ "${#QML_FILES[@]}" -gt 0 ]; then
        if has_plasma_qml; then
            echo "==> Running Plasma QML lint ($QMLLINT_BIN)..."
            "$QMLLINT_BIN" "${QML_FILES[@]}"
        else
            echo "==> Running Plasma QML syntax-only lint ($QMLLINT_BIN; org.kde.plasma.plasmoid not installed)..."
            "$QMLLINT_BIN" --bare --import disable --type disable --property disable --unqualified disable --plugin disable --alias disable "${QML_FILES[@]}"
        fi
    else
        skip_or_fail "No Plasma QML files found"
    fi
else
    skip_or_fail "qmllint-qt6/qmllint not found; skipping Plasma QML lint"
fi

echo "==> Running shell syntax checks (bash -n)..."
SH_FILES=()
for f in "$REPO_ROOT"/scripts/*.sh "$REPO_ROOT"/frontends/xfce/*.sh; do
    if [ -f "$f" ]; then
        SH_FILES+=("$f")
        bash -n "$f"
    fi
done

if command -v shellcheck >/dev/null 2>&1; then
    if [ "${#SH_FILES[@]}" -gt 0 ]; then
        echo "==> Running shellcheck..."
        shellcheck "${SH_FILES[@]}"
    fi
else
    skip_or_fail "shellcheck not found; skipping shell lint"
fi

if command -v dbus-run-session >/dev/null 2>&1; then
    if [ "$HAS_PIL" -eq 1 ]; then
        echo "==> Running D-Bus daemon + mock MPRIS integration test..."
        dbus-run-session -- env TASKBAR_LYRICS_DBUS_TEST=1 PYTHONPATH="$REPO_ROOT/daemon" \
            "$PY" -m unittest tests.integration.test_daemon_ipc -v
    else
        skip_or_fail "test_daemon_ipc (Pillow/PIL not installed in $PY)"
    fi

    if [ -f "$REPO_ROOT/tests/integration/test_bridge_waybar_ipc.py" ]; then
        echo "==> Running D-Bus bridge + Waybar + XFCE integration test..."
        dbus-run-session -- env TASKBAR_LYRICS_DBUS_TEST=1 PYTHONPATH="$REPO_ROOT/daemon" \
            "$PY" -m unittest tests.integration.test_bridge_waybar_ipc -v
    else
        skip_or_fail "tests/integration/test_bridge_waybar_ipc.py not found"
    fi
else
    skip_or_fail "dbus-run-session not found; skipping D-Bus integration tests"
fi

if [ "$RUN_LIVE" -eq 1 ]; then
    echo "==> Running live provider tests..."
    TASKBAR_LYRICS_LIVE=1 PYTHONPATH="$REPO_ROOT/daemon" \
        "$PY" -m unittest tests.live.test_live_providers -v
fi

if [ "$SKIPPED" -gt 0 ]; then
    echo "==> All executed tests passed ($SKIPPED optional check(s) skipped)."
else
    echo "==> All requested tests passed."
fi
