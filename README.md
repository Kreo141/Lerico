# Lerico — Taskbar Synced Lyrics for Cinnamon

A lightweight Linux desktop application that monitors active media playback over MPRIS/D-Bus, fetches word- or line-synced lyrics, and renders the active lyric line directly in the Linux Mint Cinnamon panel with smooth vertical slide transitions and progressive karaoke highlighting.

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
    │   └── test_highlight.js
    ├── live/
    │   ├── __init__.py
    │   └── test_live_providers.py
    ├── test_cache.py
    ├── test_chain.py
    ├── test_clock.py
    ├── test_lrc.py
    ├── test_mpris_select.py
    ├── test_providers.py
    ├── test_query.py
    └── test_sync.py
```

## Installation & Removal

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
PYTHONPATH=daemon python3 scripts/verify_providers.py
```

## Using & Customizing the Applet

- **Add / Toggle in Panel:** Right-click the Cinnamon panel → **Applets** → search for **Taskbar Lyrics** (`taskbar-lyrics@local`).
- **Move in Panel:** Right-click the panel → enable **Panel edit mode** → drag the `♪ Taskbar Lyrics` placeholder to your preferred zone/position, then turn off Panel edit mode.
- **Customize Appearance:** Right-click the applet on the panel → **Configure...** to adjust:
  - **Max Width** (`max-width`, default `450` px)
  - **Sung Text Color** (`sung-color`) and **Unsung Text Color** (`unsung-color`)
  - **Animation Duration** (`animation-ms`, default `280` ms)
  - **Overflow Mode** (`marquee` or `truncate`)
  - **Hide When Paused** (`hide-when-paused`, default `true`)
  - **Font Size** (`font-size`, `0` = theme default) and **Bold** (`bold`)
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

- **Cache directory:** `~/.cache/taskbar-lyrics/lyrics/` (stores JSON entries keyed by track metadata hash; clear with `rm -rf ~/.cache/taskbar-lyrics/lyrics/`).
- **Daemon logs:** `journalctl --user -u taskbar-lyrics -f`
- **Cinnamon applet logs:** `~/.xsession-errors` or **Looking Glass** (`Alt+F2` → type `lg` → **Logs** tab)
- **Live IPC state inspector:** `PYTHONPATH=daemon python3 scripts/lyrics_state.py --watch`
