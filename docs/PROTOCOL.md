# IPC Protocol Contract

Session D-Bus interface for communication between the `taskbar_lyrics` daemon and Lerico desktop frontends (Cinnamon, GNOME Shell, Waybar, XFCE, the standalone Focus window, and the localhost HTTP bridge).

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

---

## Localhost HTTP-to-D-Bus Bridge

For clients that cannot talk to Session D-Bus directly (such as the KDE Plasma 6 QML Plasmoid), `taskbar_lyrics.bridge` exposes a loopback-only HTTP bridge (`taskbar-lyrics-bridge.service`).

- **Default bind address:** `127.0.0.1:41937` (loopback only; non-loopback binds are rejected)
- **CLI entry point:** `lerico-bridge serve [--host 127.0.0.1] [--port 41937] [-v]` (also `get-state`, `seek <position_ms>`, `refetch`, `ping`)

### Security Headers & Request Validation
Every HTTP request is validated before dispatch:
- Requests carrying an `Origin` header are rejected with `403 Forbidden` (blocks browser cross-origin requests).
- `OPTIONS` requests are rejected with `403 Forbidden`.
- `Host` must resolve to `127.0.0.1`, `localhost`, or `[::1]` (with optional `:port`); otherwise `403 Forbidden`.
- Every `POST` request must include a non-empty `X-Lerico-Client` header (for example `X-Lerico-Client: plasma`); otherwise `403 Forbidden`.

### Endpoints
- `GET /health` -> `200 OK`
  ```json
  {
    "ok": true,
    "daemon_available": true,
    "version": "2.0.0",
    "seq": 123,
    "bridge_rev": 4
  }
  ```
- `GET /state` -> `200 OK`
  Returns the full `Daemon1` State JSON object (or a default `NoPlayer` snapshot when the daemon is unavailable) augmented with:
  - `daemon_available` (`bool`): whether `org.taskbarlyrics.Daemon` is currently owned on Session D-Bus.
  - `bridge_monotonic` (`float`): bridge `time.monotonic()` timestamp when the response was serialized, allowing non-GLib clients (such as QML using `Date.now()`) to align `anchor_monotonic` without clock skew.
  - `bridge_rev` (`int`): monotonically increasing revision incremented on every daemon state update and availability transition.
- `GET /events?since_seq=<int>&since_rev=<int>&timeout=<float>` -> `200 OK` or `204 No Content`
  Long-poll endpoint waiting on discrete state or availability transitions:
  - If `since_rev` is provided, waits until `bridge_rev > since_rev`.
  - Otherwise if `since_seq == -1`, returns immediately; else waits until `seq != since_seq` or `bridge_rev` changes (daemon appeared/vanished).
  - `timeout` is clamped to `[0.1, 60.0]` seconds (default `25.0`).
  - Returns `200 OK` with the augmented state JSON on change, or `204 No Content` on timeout.
- `POST /seek`
  Request body: `{"position_ms": 6000}` (`position_ms` must be a finite non-negative number; booleans, `NaN`/`Infinity`, negative values, or invalid JSON return `400 Bad Request`).
  Marshals `Daemon1.Command('{"action":"seek","position_ms":...}')` onto the GLib main loop.
  Returns `200 {"ok": true}`, or `503 {"ok": false, "error": "daemon_unavailable"}` if the daemon is offline.
- `POST /refetch`
  Marshals `Daemon1.Refetch()` onto the GLib main loop.
  Returns `200 {"ok": true|false}`, or `503 {"ok": false, "error": "daemon_unavailable"}` if the daemon is offline.

---

## Standalone Focus Window D-Bus Control

The standalone GTK3 Focus companion window (`taskbar_lyrics.focus_window`, launched via `lerico-focus`) is used by bar frontends such as Waybar and XFCE GenMon. It registers a single-instance Session D-Bus object so repeated clicks toggle or focus the existing window instead of spawning duplicates.

- **Bus:** Session D-Bus
- **Bus name:** `org.taskbarlyrics.FocusWindow`
- **Object path:** `/org/taskbarlyrics/FocusWindow`
- **Interface:** `org.taskbarlyrics.FocusWindow`

### Methods
- `Toggle() -> b` — Toggles visibility of the Focus window.
- `Show() -> b` — Shows and raises the Focus window.
- `Hide() -> b` — Hides the Focus window.
- `Close() -> b` — Closes the Focus window process.

When invoked via `lerico-focus` while another instance already owns `org.taskbarlyrics.FocusWindow`, the launcher sends `Toggle()` (or the method matching `--show` / `--hide` / `--close`) and exits `0`.
