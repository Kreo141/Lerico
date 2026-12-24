# Lerico — Synced lyrics for Linux desktops

Lerico shows the current synced lyric line in your Linux panel or status bar. Hover over the line or click it to open **Focus**, a floating view that follows the song, adapts to cover art colors, and lets you jump to any lyric.

![Focus above the Cinnamon panel during Low Tide. The words “We left the” are highlighted in peach in both the card and the panel.](docs/screenshots/focus.png)

*Lerico running in Cinnamon with the sample track “Low Tide” by Mara Vale. The cover art sets the highlight color for the lyrics and seek bar.*

## Supported distributions & desktop environments

The Python daemon talks to any MPRIS-compatible media player over Session D-Bus. Frontends share the same karaoke highlight math and Focus experience across desktop environments.

| Desktop / Bar | Target | Debian / Ubuntu / Mint (`apt`) | Fedora (`dnf`) | Arch (`pacman`) | openSUSE (`zypper`) |
| --- | --- | --- | --- | --- | --- |
| **Cinnamon** | `cinnamon` | Supported | Supported | Supported | Supported |
| **GNOME Shell 45–48** | `gnome` | Supported | Supported | Supported | Supported |
| **KDE Plasma 6 (KF6 / Qt 6)** | `plasma` | Supported | Supported | Supported | Supported |
| **Waybar** | `waybar` | Supported | Supported | Supported | Supported |
| **XFCE** (`xfce4-genmon-plugin`) | `xfce` | Supported | Supported | Supported | Supported |
| **Daemon + CLI / Focus only** | `daemon-only` | Supported | Supported | Supported | Supported |
| **GNOME Shell ≤ 44** | — | Out of scope (pre-ESM legacy `imports.*` extension API) | — | — | — |
| **KDE Plasma 5 (KF5 / Qt 5)** | — | Out of scope (legacy KF5 `KPackage`/QML API superseded by Plasma 6) | — | — | — |

## System dependencies

Lerico uses `/usr/bin/python3` by default (even inside a virtual environment), falling back to `python3` on `PATH` if `/usr/bin/python3` is missing. Set `TASKBAR_LYRICS_PYTHON` to override it.

Core daemon packages (`dbus`, `gi`, `yaml`, `PIL`) plus optional per-DE tools:

### Debian / Ubuntu / Linux Mint (`apt`)

```bash
# Core daemon
sudo apt install -y python3-dbus python3-gi python3-yaml python3-pil

# Optional per-DE tools (install what you use)
sudo apt install -y libglib2.0-dev-bin        # GNOME (glib-compile-schemas)
sudo apt install -y libkf6package-bin         # KDE Plasma 6 (kpackagetool6)
sudo apt install -y waybar gir1.2-gtk-3.0     # Waybar + standalone Focus window
sudo apt install -y xfce4-genmon-plugin gir1.2-gtk-3.0  # XFCE + standalone Focus window
```

### Fedora (`dnf`)

```bash
# Core daemon
sudo dnf install -y python3-dbus python3-gobject python3-pyyaml python3-pillow

# Optional per-DE tools
sudo dnf install -y glib2-devel               # GNOME
sudo dnf install -y kf6-kpackage              # KDE Plasma 6
sudo dnf install -y waybar gtk3               # Waybar + standalone Focus window
sudo dnf install -y xfce4-genmon-plugin gtk3  # XFCE + standalone Focus window
```

### Arch Linux / Manjaro / EndeavourOS (`pacman`)

```bash
# Core daemon
sudo pacman -S --needed python-dbus python-gobject python-yaml python-pillow

# Optional per-DE tools
sudo pacman -S --needed glib2                 # GNOME
sudo pacman -S --needed kpackage              # KDE Plasma 6
sudo pacman -S --needed waybar gtk3           # Waybar + standalone Focus window
sudo pacman -S --needed xfce4-genmon-plugin gtk3  # XFCE + standalone Focus window
```

### openSUSE (`zypper`)

```bash
# Core daemon
sudo zypper install python3-dbus-python python3-gobject python3-PyYAML python3-Pillow

# Optional per-DE tools
sudo zypper install glib2-tools               # GNOME
sudo zypper install kf6-kpackage              # KDE Plasma 6
sudo zypper install waybar typelib-1_0-Gtk-3_0  # Waybar + standalone Focus window
sudo zypper install xfce4-panel-plugin-genmon typelib-1_0-Gtk-3_0  # XFCE + standalone Focus window
```

You can inspect your distro and missing dependencies anytime without modifying your system:

```bash
bash scripts/install.sh --check-deps
bash scripts/install.sh --check-deps --de gnome,waybar
```

## Installation and removal

### Install

Multi-distribution and multi-desktop support debuted in [v2.0.0](https://github.com/Kreo141/Lerico/releases/tag/v2.0.0). If you are upgrading from an earlier release, [download the v2.0.0 ZIP](https://github.com/Kreo141/Lerico/archive/refs/tags/v2.0.0.zip) and extract it before running the installer.

Run the installer from the project directory. With no flags, `--de auto` detects your active desktop environment (keeping Cinnamon's default workflow 100% unchanged):

```bash
bash scripts/install.sh
```

Select one or more explicit targets with `--de`:

```bash
bash scripts/install.sh --de cinnamon
bash scripts/install.sh --de gnome
bash scripts/install.sh --de plasma
bash scripts/install.sh --de waybar
bash scripts/install.sh --de xfce
bash scripts/install.sh --de gnome,waybar
bash scripts/install.sh --de daemon-only
```

Installer flags:

| Flag | Description |
| --- | --- |
| `--de <targets>` | Comma-separated target(s): `auto`, `cinnamon`, `gnome`, `plasma`, `waybar`, `xfce`, `daemon-only` (default: `auto`) |
| `--check-deps` | Run dependency check for selected target(s), print the distro-specific install command if missing, and exit |
| `--skip-tests` | Skip running `scripts/run_tests.sh` before installing |
| `--no-systemd` | Write unit files and copy frontends without running `systemctl --user`, `gsettings`, `dbus-send`, `gnome-extensions`, or `kpackagetool6` |
| `--dry-run` | Print planned actions without modifying files or services |
| `-h`, `--help` | Show usage help |

Installed paths:

- Daemon: `~/.local/share/taskbar-lyrics/`
- Launcher wrappers: `~/.local/bin/{lerico-bridge,lerico-focus,lerico-waybar,lerico-xfce-genmon}`
- Systemd user unit: `~/.config/systemd/user/taskbar-lyrics.service` (and `taskbar-lyrics-bridge.service` when `plasma` is installed)
- Per-DE frontends:
  - Cinnamon: `~/.local/share/cinnamon/applets/taskbar-lyrics@local/`
  - GNOME Shell: `~/.local/share/gnome-shell/extensions/taskbar-lyrics@lerico.local/`
  - KDE Plasma 6: installed via `kpackagetool6` (or `~/.local/share/plasma/plasmoids/org.taskbarlyrics.plasma/`)
  - Waybar snippet & CSS: `~/.local/share/taskbar-lyrics/frontends/waybar/` (never overwrites `~/.config/waybar/config`)
  - XFCE GenMon script: `~/.local/bin/lerico-xfce-genmon.sh`

### Uninstall

```bash
# Stop services and remove daemon, wrappers, and all installed frontends
bash scripts/uninstall.sh

# Remove a single frontend (also stops/removes the bridge when --de plasma)
bash scripts/uninstall.sh --de waybar
bash scripts/uninstall.sh --de plasma
```

Uninstaller flags: `--de <all|auto|cinnamon|gnome|plasma|waybar|xfce|daemon-only>`, `--no-systemd`, `--dry-run`, `-h|--help`. Your cache in `~/.cache/taskbar-lyrics/` and config in `~/.config/taskbar-lyrics/config.json` are always preserved.

## Using Focus

Play a song in Spotify, VLC or a browser that supports MPRIS. When Lerico finds synced lyrics, the current line appears in your panel or bar. Focus opens above a bottom panel or below a top panel.

| Action | How to use Focus |
| --- | --- |
| Keep lyrics visible while you work | Click the pin in the top-right corner. Click the panel lyric to close Focus and clear the pin. |
| Find a verse | Scroll with the mouse wheel. Hover over a line to see its timestamp, then click it to jump there. |
| Return to the current line | Click **Now singing** or wait three seconds after scrolling. |
| Seek to a specific time | Click or drag the seek bar. Dragging previews the time and seeks on release. The player must report a track duration. |

<details>
<summary>See Focus pinned while browsing lyrics</summary>

![Pinned Focus at 1:27 with the lyric “And the tide rolled in” highlighted under the pointer at 1:35 and the Now singing button below.](docs/screenshots/browse.png)

Clicking **And the tide rolled in** jumps to 1:35. Clicking **Now singing** brings the current line back into view without changing playback.

</details>

## Desktop setup & customization

### Cinnamon

Right-click the panel lyric and choose **Configure…**. The applet hides when playback stops or lyrics are unavailable. By default, it also hides when you pause.

- **Panel** — Set the maximum lyric width (`450` px by default), choose marquee scrolling or ellipsis for long lines, and adjust the font, colors and transition speed.
- **Focus** — Resize the card (default `380 × 440` px) or disable the overlay. Turn off **Use album colors in Focus and the panel** to use the configured colors exactly. Custom lyric colors take precedence even with album colors enabled.
- **Placement** — Right-click the panel and enable **Panel edit mode**. Drag the `♪ Taskbar Lyrics` placeholder into position, then turn edit mode off.
- **Missing applet** — Right-click the panel, open **Applets** and search for **Taskbar Lyrics** (`taskbar-lyrics@local`).
- **Wrong lyrics** — Right-click the applet and choose **Refetch lyrics** to clear the current track’s cache entry and search again.

<details>
<summary>Applet settings and defaults</summary>

| Setting | Default |
| --- | --- |
| Panel width limit (`max-width`) | 450 px |
| Long lines (`overflow-mode`) | `marquee` |
| Line transition (`animation-ms`) | 280 ms |
| Font (`font-size`, `bold`) | Theme size (`0`), bold |
| Hide when paused (`hide-when-paused`) | On |
| Focus (`enable-hover-expand`) | On |
| Card size (`overlay-width`, `overlay-height`) | 380 × 440 px |
| Album colors (`accent-tint`) | On |
| Manual colors (`sung-color`, `unsung-color`) | White and 45% opaque white |

</details>

### GNOME Shell 45–48

The installer copies `taskbar-lyrics@lerico.local`, compiles its GSettings schema with `glib-compile-schemas`, and runs `gnome-extensions enable taskbar-lyrics@lerico.local`.

- On Wayland, log out and back in after installing a new extension. On X11, press `Alt+F2`, type `r`, and press Enter.
- Open **Extensions → Lerico — Taskbar Lyrics → Settings** (GTK4/Libadwaita preferences) to adjust panel box (`left`/`center`/`right`), max width, overflow mode, font size, colors, album tint, and Focus card dimensions.
- Click the panel lyric to open/pin Focus, or open the indicator menu for **Open Focus**, **Refetch lyrics**, and **Preferences…**.

### KDE Plasma 6

The installer installs `org.taskbarlyrics.plasma` via `kpackagetool6` and enables `taskbar-lyrics-bridge.service` (the loopback HTTP-to-D-Bus bridge on `127.0.0.1:41937`).

- Right-click your Plasma panel → **Add or Manage Widgets** → search for **Lerico — Taskbar Lyrics**.
- Click the compact lyric to open Focus; right-click the widget for **Refetch lyrics** and **Configure…**.
- Bridge logs: `journalctl --user -u taskbar-lyrics-bridge -f`.

### Waybar

The installer copies the Waybar snippet and stylesheet to `~/.local/share/taskbar-lyrics/frontends/waybar/` without editing your existing Waybar config.

1. In `~/.config/waybar/config` (or `config.jsonc`), include the module snippet and place `"custom/lerico"` in `"modules-center"` or `"modules-right"` (use the expanded `/home/<user>/...` path if your Waybar build does not expand `~`):
   ```jsonc
   "include": ["~/.local/share/taskbar-lyrics/frontends/waybar/config.jsonc"],
   "modules-center": ["custom/lerico"]
   ```
2. In `~/.config/waybar/style.css`, import the stylesheet (use `/home/<user>/...` if GTK CSS does not expand `~`):
   ```css
   @import url("~/.local/share/taskbar-lyrics/frontends/waybar/style.css");
   ```
3. Ensure `~/.local/bin` is on your `PATH` (or update `"exec"` to the full path of `lerico-waybar`). Left-click toggles the standalone Focus window; right-click triggers **Refetch lyrics**.

### XFCE

The installer copies `lerico-xfce-genmon.sh` to `~/.local/bin/lerico-xfce-genmon.sh`.

1. Right-click your XFCE panel → **Panel → Add New Items…** → **Generic Monitor** (`xfce4-genmon-plugin`).
2. Open **Properties**:
   - **Command:** `~/.local/bin/lerico-xfce-genmon.sh` (or full path `/home/<you>/.local/bin/lerico-xfce-genmon.sh`)
   - **Label:** unchecked
   - **Period (s):** `1` (or `0.5` for smoother progress)
3. Click the lyric in the panel to open the standalone Focus window.

### Standalone Focus Window

Any bar, window manager, or keybinding can launch the reusable GTK3 Focus companion window:

```bash
lerico-focus           # toggle open/closed (single-instance via D-Bus)
lerico-focus --show    # show and raise
lerico-focus --hide    # hide
lerico-focus --close   # close
```

Flags: `--width N`, `--height N`, `--no-accent-tint`, `--sung-color STR`, `--unsung-color STR`.

## How it works

The Python service follows MPRIS playback events over D-Bus. Frontends calculate progress locally between events (directly over Session D-Bus for Cinnamon, GNOME, Waybar, XFCE, and the standalone Focus window, or via the loopback HTTP bridge for KDE Plasma 6), so they can highlight words smoothly without sending an IPC message for every frame. It uses word timestamps when available and estimates progress between line timestamps otherwise.

Lerico tries these providers in order by default.

1. **LRCLIB** supplies word-synced YAML (`lyricsfile`) or line-synced LRC.
2. **NetEase Cloud Music** supplies YRC or LRC.
3. **Kugou** supplies KRC or LRC.

Focus uses cached artwork from the player. If the player provides no artwork, Focus falls back to a gradient with peach highlights.

## Daemon configuration

To override the defaults, create `~/.config/taskbar-lyrics/config.json`.

```json
{
  "offset_ms": 0,
  "providers": ["lrclib", "netease", "kugou"],
  "negative_ttl_hours": 24,
  "ignore_players": ["playerctld"],
  "fetch_timeout": 8
}
```

If lyrics appear late, increase `offset_ms`. A value of `250` shows them a quarter of a second earlier. A negative value delays them. Reorder `providers` to change which service Lerico tries first.

## Cache and logs

- **Cache directory:** `~/.cache/taskbar-lyrics/lyrics/` (lyrics JSON) and `~/.cache/taskbar-lyrics/art/` (cached album cover artwork).
- **Daemon logs:** `journalctl --user -u taskbar-lyrics -f`
- **Plasma bridge logs:** `journalctl --user -u taskbar-lyrics-bridge -f`
- **Cinnamon applet logs:** `~/.xsession-errors` or **Looking Glass** (`Alt+F2` → type `lg` → **Logs** tab)
- **GNOME extension logs:** `journalctl --user -f -o cat /usr/bin/gnome-shell`
- **Live IPC state inspector:** `PYTHONPATH=daemon /usr/bin/python3 scripts/lyrics_state.py --watch`

## Running tests

```bash
# Unit tests, cross-frontend JS checks, schema/QML/shell checks, and D-Bus integration tests
# (optional runners such as cjs, gjs, qmllint, shellcheck, or Pillow skip cleanly when absent)
bash scripts/run_tests.sh

# Fail if any optional test runner or package is missing
bash scripts/run_tests.sh --strict

# Include live HTTP provider tests
bash scripts/run_tests.sh --live

# Live provider benchmark table
PYTHONPATH=daemon /usr/bin/python3 scripts/verify_providers.py
```

<details>
<summary>Project directory structure</summary>

```text
Lerico/
├── README.md
├── docs/
│   ├── screenshots/
│   │   ├── focus.png
│   │   └── browse.png
│   ├── PROTOCOL.md
│   └── SPEC.md
├── daemon/
│   └── taskbar_lyrics/
│       ├── __init__.py
│       ├── __main__.py
│       ├── art.py
│       ├── bridge.py
│       ├── cache.py
│       ├── clock.py
│       ├── config.py
│       ├── daemon.py
│       ├── distro.py
│       ├── focus_window.py
│       ├── highlight.py
│       ├── ipc.py
│       ├── lrc.py
│       ├── models.py
│       ├── mpris.py
│       ├── query.py
│       ├── sync.py
│       ├── waybar.py
│       ├── xfce.py
│       └── providers/
│           ├── __init__.py
│           ├── chain.py
│           ├── http.py
│           ├── kugou.py
│           ├── lrclib.py
│           └── netease.py
├── applet/
│   └── taskbar-lyrics@local/
│       ├── applet.js
│       ├── highlight.js
│       ├── metadata.json
│       ├── overlay.js
│       ├── settings-schema.json
│       └── stylesheet.css
├── frontends/
│   ├── gnome/
│   │   └── taskbar-lyrics@lerico.local/
│   │       ├── extension.js
│   │       ├── highlight.js
│   │       ├── metadata.json
│   │       ├── overlay.js
│   │       ├── prefs.js
│   │       ├── schemas/
│   │       │   └── org.gnome.shell.extensions.taskbar-lyrics.gschema.xml
│   │       └── stylesheet.css
│   ├── plasma/
│   │   └── org.taskbarlyrics.plasma/
│   │       ├── metadata.json
│   │       └── contents/
│   │           ├── config/
│   │           │   ├── config.qml
│   │           │   └── main.xml
│   │           └── ui/
│   │               ├── CompactRepresentation.qml
│   │               ├── FullRepresentation.qml
│   │               ├── configGeneral.qml
│   │               ├── highlight.js
│   │               └── main.qml
│   ├── waybar/
│   │   ├── config.jsonc
│   │   └── style.css
│   └── xfce/
│       └── lerico-xfce-genmon.sh
├── systemd/
│   ├── taskbar-lyrics.service
│   └── taskbar-lyrics-bridge.service
├── scripts/
│   ├── install.sh
│   ├── lyrics_state.py
│   ├── mock_mpris.py
│   ├── register_applet.py
│   ├── run_tests.sh
│   ├── uninstall.sh
│   └── verify_providers.py
└── tests/
    ├── fixtures/
    ├── integration/
    │   ├── __init__.py
    │   ├── test_bridge_waybar_ipc.py
    │   └── test_daemon_ipc.py
    ├── js/
    │   ├── check_syntax.js
    │   ├── test_all_frontends.mjs
    │   ├── test_gnome_gjs.js
    │   ├── test_highlight.js
    │   └── test_hover_logic.js
    ├── live/
    │   ├── __init__.py
    │   └── test_live_providers.py
    └── test_{art,bridge,cache,chain,clock,distro,frontends_static,highlight_py,installer,lrc,mpris_select,providers,query,sync,waybar,xfce}.py
```

</details>
