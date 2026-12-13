# IPC Protocol Contract

Session D-Bus interface for communication between `taskbar_lyrics` daemon and `taskbar-lyrics@local` Cinnamon panel applet.

- **Bus:** Session D-Bus
- **Bus name:** `org.taskbarlyrics.Daemon`
- **Object path:** `/org/taskbarlyrics/Daemon`
- **Interface:** `org.taskbarlyrics.Daemon1`

## Methods
- `GetState() -> s`
  Returns current state serialized as a JSON string.
- `Refetch() -> b`
  Drops the cache entry for the currently playing track and initiates a fresh lyrics lookup. Returns `true` if a refetch was triggered, `false` if no active track is present.
- `Ping() -> s`
  Returns the daemon version string (`taskbar_lyrics.__version__`).
- `Command(s payload_json) -> b`
  Executes a JSON-encoded command payload on the daemon (for example `{"action": "seek", "position_ms": 6000}`). Returns `true` if the command succeeded, `false` on invalid JSON, non-object payload, or unsupported/failed action.
- `Seek(x position_ms) -> b`
  Seeks the active MPRIS player to `position_ms` (in milliseconds, before `offset` adjustment) and updates the playback clock. Returns `true` if the seek request was dispatched.

## Signals
- `StateChanged(s json)`
  Emitted only on discrete state transitions:
  - Active player change
  - Track change
  - Lyrics status change
  - Line index change
  - Playback status change (`Playing` / `Paused` / `Stopped` / `NoPlayer`)
  - Seek or clock anchor correction
  - Playback rate change

  **Never** emit `StateChanged` at tick rate (30–60 Hz). Clients interpolate playback position locally between anchors.

## State JSON Schema

```json
{
  "version": 1,
  "seq": 123,
  "status": "Playing|Paused|Stopped|NoPlayer",
  "player": "spotify",
  "track": {
    "artist": "",
    "title": "",
    "album": "",
    "length": 213.5,
    "art_path": "/home/user/.cache/taskbar-lyrics/art/abc123.jpg",
    "accent_color": "#3d85a8"
  },
  "art_path": "/home/user/.cache/taskbar-lyrics/art/abc123.jpg",
  "accent_color": "#3d85a8",
  "lyrics_status": "none|loading|found|not_found|instrumental|error",
  "provider": "lrclib",
  "word_synced": true,
  "line_index": -1,
  "line_count": 57,
  "line": {
    "text": "..",
    "start": 18.83,
    "end": 22.08,
    "words": [
      [18.83, 19.08, "We're "]
    ]
  },
  "lines": [
    {
      "index": 0,
      "start": 18.83,
      "end": 22.08,
      "text": "..",
      "words": [
        [18.83, 19.08, "We're "]
      ]
    }
  ],
  "next_line": "text or null",
  "position": 19.2,
  "anchor_monotonic": 12345.678,
  "rate": 1.0,
  "progress": 0.12,
  "offset": 0.0
}
```

### Field Notes
- `line` is `null` when `line_index < 0`, `lyrics_status != "found"`, or no lines exist.
- `line.end` is already the **effective end** computed by `sync.effective_end`.
- `position` is the playback position (seconds, with `offset` already applied) sampled at `anchor_monotonic`.
- `anchor_monotonic` is Python `time.monotonic()` (`CLOCK_MONOTONIC` on Linux, matching `GLib.get_monotonic_time() / 1e6` in `cjs`).
- Client interpolated position: `position + (status == "Playing" ? (now - anchor_monotonic) * rate : 0)`.
- `line_index` of `-1` means playback position is before the first lyric line.
- `offset` is `offset_ms / 1000.0` from configuration.
- `art_path` (at top level and duplicated in `track.art_path`) is the resolved local filesystem path to cached or local album artwork, or `""` when unavailable.
- `accent_color` (at top level and duplicated in `track.accent_color`) is a dark-mode friendly `#rrggbb` ambient accent hex color extracted from `art_path`, or `""` when unavailable.
- `lines` is the full list of lyric lines (`{"index", "start", "end", "text", "words"}`) when `lyrics_status == "found"` and lines exist, or `[]` otherwise. Each `end` is computed by `sync.effective_end`.
