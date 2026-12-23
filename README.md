# Lerico — Synced lyrics for Cinnamon

Lerico shows the current lyric in your Linux Mint Cinnamon panel. Hover over the line or click it to open **Focus**, a floating view that follows the song and lets you jump to any lyric.

![Focus above the Cinnamon panel during Low Tide. The words “We left the” are highlighted in peach in both the card and the panel.](docs/screenshots/focus.png)

*Lerico running in Cinnamon with the sample track “Low Tide” by Mara Vale. The cover art sets the highlight color for the lyrics and seek bar.*

## Installation and removal

The scripts use `/usr/bin/python3` by default, even inside a virtual environment. Make sure `python3-dbus`, `python3-gi`, `python3-yaml` and `python3-pil` are installed. You can set `TASKBAR_LYRICS_PYTHON` to use another interpreter for the scripts.

### Install

The Focus redesign shown above debuted in [v1.1.0](https://github.com/Kreo141/Lerico/releases/tag/v1.1.0). If you have v1.0.1, [download the v1.1.0 ZIP](https://github.com/Kreo141/Lerico/archive/refs/tags/v1.1.0.zip) and extract it before running the installer.

Run the installer from the project directory.

```bash
bash scripts/install.sh
```

The installer runs the tests, backs up your enabled applet list in `~/.cache/taskbar-lyrics/` when registering the applet, and enables `taskbar-lyrics.service` to start at login.

- The daemon lives in `~/.local/share/taskbar-lyrics/`.
- The applet lives in `~/.local/share/cinnamon/applets/taskbar-lyrics@local/`.
- The systemd user service lives in `~/.config/systemd/user/taskbar-lyrics.service`.

### Uninstall

```bash
bash scripts/uninstall.sh
```

This stops and disables the service, unregisters the applet and removes installed files. The cache in `~/.cache/taskbar-lyrics/` stays in place.

## Using Focus

Play a song in Spotify, VLC or a browser that supports MPRIS. When Lerico finds synced lyrics, the current line appears in the panel. Focus opens above a bottom panel or below a top panel.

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

### Customize the applet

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

## How it works

The Python service follows MPRIS playback events over D-Bus. The Cinnamon applet calculates progress locally between events, so it can highlight words smoothly without sending a D-Bus message for every frame. It uses word timestamps when available and estimates progress between line timestamps otherwise.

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
- **Cinnamon applet logs:** `~/.xsession-errors` or **Looking Glass** (`Alt+F2` → type `lg` → **Logs** tab)
- **Live IPC state inspector:** `PYTHONPATH=daemon /usr/bin/python3 scripts/lyrics_state.py --watch`

## Running tests

```bash
# Unit tests, JS checks, and D-Bus integration test
bash scripts/run_tests.sh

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

</details>
