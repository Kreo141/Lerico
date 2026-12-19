# Lerico — Taskbar Synced Lyrics for Cinnamon

Lerico follows media playback over MPRIS/D-Bus and displays word- or line-synced lyrics in the Linux Mint Cinnamon panel. Open **Focus** to read the surrounding lyrics and jump to any line without switching windows.

## Features
- **Automatic Boot Startup:** Runs as a `systemd --user` D-Bus service (`taskbar-lyrics.service`) with `Restart=on-failure` and `WantedBy=default.target`.
- **Event-Driven MPRIS Monitoring:** Listens to `org.mpris.MediaPlayer2.Player` (`PropertiesChanged`, `Seeked`, `NameOwnerChanged`) across Spotify, browsers, VLC, and other MPRIS players, with a smooth 30–60 Hz local monotonic clock.
- **Synced Lyrics Fallback Chain:**
  1. **LRCLIB** (primary) — supports word-synced YAML `lyricsfile` (`hasWordSync`) and line-synced `.lrc`.
  2. **NetEase Cloud Music** (fallback 1) — supports word-synced `yrc` and line-synced `lrc`, with credit-line filtering.
  3. **Kugou** (fallback 2) — supports decoded word-synced `krc` and `lrc` fallback, with credit-line filtering.
- **Native Cinnamon Applet (`taskbar-lyrics@local`):**
  - Displays only the current lyric line inside a clipped container.
  - Vertical slide + fade transitions (`Clutter.Actor.ease` with `EASE_OUT_QUAD`) on line changes.
  - Progressive Pango-markup karaoke highlighting (word-level timestamps when available, smooth time-based interpolation for line-synced `.lrc`).
  - Automatic marquee scrolling or truncation for long lines, and auto-hide when paused/stopped or when no lyrics exist.
- **Focus lyrics overlay**
  - A waveform and the current lyric stay in the horizontal panel while the card is open. The card opens above a bottom panel or below a top panel.
  - A full-width crop of cached album art fades into a dark background. The artwork accent colors the sung words and seek bar. With no artwork, the card uses a gradient and peach highlights.
  - The larger active line follows playback. You can pin the card, browse the lyrics and seek using either the timeline or a lyric.

## Project Directory Structure

```text
Lerico/
├── README.md
├── docs/
│   ├── PROTOCOL.md
│   └── SPEC.md
├── daemon/
│   └── taskbar_lyrics/
│       ├── __init__.py
│       ├── __main__.py
│       ├── art.py
│       ├── cache.py
│       ├── clock.py
│       ├── config.py
│       ├── daemon.py
│       ├── ipc.py
│       ├── lrc.py
│       ├── models.py
│       ├── mpris.py
│       ├── query.py
│       ├── sync.py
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
├── systemd/
│   └── taskbar-lyrics.service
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
    │   └── test_daemon_ipc.py
    ├── js/
    │   ├── check_syntax.js
    │   ├── test_highlight.js
    │   └── test_hover_logic.js
    ├── live/
    │   ├── __init__.py
    │   └── test_live_providers.py
    └── test_{art,cache,chain,clock,lrc,mpris_select,providers,query,sync}.py
```

## Installation & Removal

> **Python Interpreter Note:** The scripts always use the system interpreter `/usr/bin/python3` (needs the apt packages `python3-dbus`, `python3-gi`, `python3-yaml`, `python3-pil`), so an active virtualenv doesn't matter. Override with `TASKBAR_LYRICS_PYTHON=...`.

### Install
```bash
bash scripts/install.sh
```
This runs the unit/syntax/integration test suite, copies the daemon to `~/.local/share/taskbar-lyrics/`, copies the applet to `~/.local/share/cinnamon/applets/taskbar-lyrics@local/`, installs and enables `~/.config/systemd/user/taskbar-lyrics.service`, and safely registers the applet in `org.cinnamon enabled-applets` (creating a backup in `~/.cache/taskbar-lyrics/`).

### Uninstall
```bash
bash scripts/uninstall.sh
```
Stops/disables the systemd service, unregisters the applet, and removes installed files while preserving `~/.cache/taskbar-lyrics/`.

## Running Tests
```bash
# Unit tests, JS checks, and D-Bus integration test
bash scripts/run_tests.sh

# Include live HTTP provider tests
bash scripts/run_tests.sh --live

# Live provider benchmark table
PYTHONPATH=daemon /usr/bin/python3 scripts/verify_providers.py
```

## Using & Customizing the Applet

- **Add / Toggle in Panel:** Right-click the Cinnamon panel → **Applets** → search for **Taskbar Lyrics** (`taskbar-lyrics@local`).
- **Move in Panel:** Right-click the panel → enable **Panel edit mode** → drag the `♪ Taskbar Lyrics` placeholder to your preferred zone/position, then turn off Panel edit mode.
- **Open Focus** by hovering over or clicking the panel lyric. Click the pin to keep it open while using other windows. Click the panel lyric again to dismiss it and clear the pin. The applet still respects the hide-when-paused setting and hides when playback stops or lyrics are unavailable.
- **Seek** by hovering over a line to reveal its timestamp and clicking the line. You can also click or drag the seek bar when the player reports a duration. Dragging previews the time and seeks once on release.
- **Browse** with the mouse wheel. Click **Now singing** to return to the current line, or wait three seconds for automatic scrolling to resume.
- **Customize Appearance:** Right-click the applet on the panel → **Configure...** to adjust:
  - **Taskbar:** `max-width` (default `450` px), `sung-color`, `unsung-color`, `animation-ms` (default `280` ms), `overflow-mode` (`marquee` / `truncate`), `hide-when-paused` (default `true`), `font-size` (`0` = theme default), and `bold`.
  - **Floating Overlay:** `enable-hover-expand` (default `true`), `overlay-width` (default `380` px), `overlay-height` (default `440` px), and `accent-tint` (default `true`). With tint enabled, Focus replaces the default sung and unsung colors with its album palette in both the panel and card. Custom colors take precedence. Turn tint off to use the exact configured colors, including the defaults.
- **Refetch Current Track:** Right-click the applet → **Refetch lyrics** (drops the cached entry and re-queries providers).

## Daemon Configuration

Optional JSON file at `~/.config/taskbar-lyrics/config.json`:

```json
{
  "offset_ms": 0,
  "providers": ["lrclib", "netease", "kugou"],
  "negative_ttl_hours": 24,
  "ignore_players": ["playerctld"],
  "fetch_timeout": 8
}
```
- `offset_ms`: Global timing offset in milliseconds (positive advances lyrics earlier, negative delays them).
- `providers`: Ordered list of lyric providers to try (`lrclib`, `netease`, `kugou`).

## Cache & Logs

- **Cache directory:** `~/.cache/taskbar-lyrics/lyrics/` (lyrics JSON) and `~/.cache/taskbar-lyrics/art/` (cached album cover artwork).
- **Daemon logs:** `journalctl --user -u taskbar-lyrics -f`
- **Cinnamon applet logs:** `~/.xsession-errors` or **Looking Glass** (`Alt+F2` → type `lg` → **Logs** tab)
- **Live IPC state inspector:** `PYTHONPATH=daemon /usr/bin/python3 scripts/lyrics_state.py --watch`
