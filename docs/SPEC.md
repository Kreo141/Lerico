### Shared contracts
**models.py** (dataclasses; times are float seconds):
```python
@dataclass
class Word: start: float; end: float; text: str          # text keeps trailing space
@dataclass
class Line: start: float; text: str; end: Optional[float]=None; words: List[Word]=field(default_factory=list)
@dataclass
class Lyrics:
    lines: List[Line]; provider: str=""; word_synced: bool=False; instrumental: bool=False
    def to_dict(self)->dict; @classmethod def from_dict(cls,d)->"Lyrics"
@dataclass
class TrackQuery:
    artist: str; title: str; album: str=""; duration: float=0.0   # 0 = unknown
    def cache_key(self)->str  # sha1 hex of f"{n(artist)}|{n(title)}|{n(album)}|{round(duration)}", n = casefold+strip+collapse spaces
    def to_dict / from_dict
@dataclass
class FetchResult:
    status: str  # "found" | "not_found" | "instrumental" | "error"
    lyrics: Optional[Lyrics]=None; provider: Optional[str]=None; errors: List[str]=field(default_factory=list)
```
Invariants: lines are sorted by start. For a line with words, `line.text == "".join(w.text for w in words)`. `word_synced` is True iff at least 50% of non-empty lines have words. Empty-text lines are allowed (instrumental breaks).

**Effective line end + progress math.** Implement in Python `sync.py` and mirror it in JS `highlight.js`, with identical constants:
- `effective_end(line, next_start)`: use `line.end` if set; otherwise `next_start`; otherwise `start + 5`. If `end - start > 10.0`, use `end = start + clamp(0.07*len(text) + 1.5, 2.0, 10.0)`. If `end <= start`, use `start + 0.5`.
- `sung_chars(line, pos)` (float, in code points):
  - With words: the sum of `len(w.text)` for words with `pos >= w.end`, plus `len(current word) * clamp((pos-w.start)/(w.end-w.start), 0, 1)` for the word containing pos. Words not yet started contribute 0.
  - Without words: `len(text) * clamp((pos-start)/(end-start), 0, 1)`.
- `progress = sung_chars / max(1, len(text))`.

**IPC contract (docs/PROTOCOL.md).** Session D-Bus, bus name `org.taskbarlyrics.Daemon`, object path `/org/taskbarlyrics/Daemon`, interface `org.taskbarlyrics.Daemon1`:
- method `GetState() -> s` (JSON)
- method `Refetch() -> b` (drop the cache entry for the current track and fetch again)
- method `Ping() -> s` (version)
- signal `StateChanged(s json)`. Emit it on: active player change, track change, lyrics status change, line index change, status change, seek/anchor correction, and rate change. **Never** emit at tick rate.

State JSON:
```json
{"version":1,"seq":123,"status":"Playing|Paused|Stopped|NoPlayer","player":"spotify",
 "track":{"artist":"","title":"","album":"","length":213.5},
 "lyrics_status":"none|loading|found|not_found|instrumental|error","provider":"lrclib","word_synced":true,
 "line_index":-1,"line_count":57,
 "line":{"text":"..","start":18.83,"end":22.08,"words":[[18.83,19.08,"We're "],...]} | null,
 "next_line":"text or null",
 "position":19.2,"anchor_monotonic":12345.678,"rate":1.0,"progress":0.12,"offset":0.0}
```
- `line.end` is already the **effective end**.
- `position` is the playback position (seconds, offset already applied) sampled at `anchor_monotonic`, which is Python `time.monotonic()`. On Linux that is CLOCK_MONOTONIC, the same clock as cjs `GLib.get_monotonic_time()/1e6`.
- Client position: `position + (status=="Playing" ? (now - anchor_monotonic)*rate : 0)`.
- `line_index` -1 means before the first line.

### Subagent A spec — lyrics parsers, providers, fallback chain
Files: `lrc.py`, `query.py`, `providers/*`, tests `test_lrc.py`, `test_query.py`, `test_providers.py`, `test_chain.py`, `tests/live/test_live_providers.py`, `tests/fixtures/*` (prefix A's fixtures `a_`), `scripts/verify_providers.py`. Touch nothing else.
- `lrc.py`:
  - `parse_lrc(text, provider="") -> Lyrics`:
    - Standard `[mm:ss.xx]`/`[mm:ss.xxx]`/`[mm:ss]`, multiple timestamps per line, and `[offset:+/-ms]`. Ignore tag lines.
    - Enhanced/A2 `<mm:ss.xx>` word stamps. Each word's end is the next stamp; the last word ends at a trailing stamp if one exists, otherwise at the next line start, otherwise at start+1.
    - Strip `\r` and trailing whitespace on line text, but keep spaces between words inside `Word.text`.
  - `parse_lyricsfile(yaml_text, provider="lrclib") -> Lyrics|None`: use `yaml.safe_load`. If yaml is missing or the input is malformed, return None.
  - `parse_yrc(text)` (NetEase).
  - `decode_krc(b64_content) -> str` and `parse_krc(text)` (Kugou; word offsets are relative to the line).
  - `filter_credits(lyrics, title, artist)`: remove lines matching `^\s*(作词|作曲|编曲|制作人|混音|母带|和声|录音|监制|出品|Lyrics by|Composed by|Produced by|Arranged by|Written by)\s*[:：]`, and the first-line `Title - Artist` banner.
  - Set `word_synced` per the invariant.
- `query.py`:
  - `build_query(artist(str|list), title, album, length_us) -> TrackQuery`: join artist lists with ", ". Strip a trailing " - Topic". If artist is empty and the title contains " - ", split it into artist/title.
  - `clean_title(s)`: remove `(Official Video|Official Music Video|Lyric Video|Lyrics|Audio|Visualizer|HD|4K|Remaster(ed)?( \d{4})?)` in ()/[], `- Remastered ...`, and `feat./ft.` suffixes.
  - `query_variants(q)`: the original, plus a cleaned variant if different.
  - `normalize(s)`: NFKD, remove accents, casefold, drop punctuation.
  - `similarity(a,b)`: difflib ratio on normalized strings, or 1.0 if one contains the other.
  - `score_candidate(q, title, artist, duration) -> float|None`: return None if title_sim < 0.6, or artist_sim < 0.5, or both durations are known and differ by more than 6 s.
- `providers/http.py`: `HttpClient` with `get_json(url, params, headers, timeout)` and `get_bytes(...)` via urllib, raising `ProviderError`. Default UA `taskbar-lyrics/1.0 (https://github.com/local/taskbar-lyrics)`. Each provider takes `http=None` (injectable fake for tests).
- Providers expose `.name` and `fetch(query, timeout) -> FetchResult`. They never raise: network/parse errors give status "error"; a clean miss gives "not_found".
  - `LrclibProvider`: if duration is known, call `/api/get` first (404 counts as a miss); then `/api/search` with track_name+artist_name, then with `q=`. Pick the best `score_candidate` that has syncedLyrics or lyricsfile. Prefer `lyricsfile` when `hasWordSync`, else `syncedLyrics`. `instrumental` gives FetchResult status "instrumental".
  - `NeteaseProvider`: search, then lyric/v1. Prefer yrc, then lrc. Apply filter_credits.
  - `KugouProvider`: search, then download krc (decode). On failure, download lrc. Apply filter_credits.
- `providers/chain.py` + `providers/__init__.py` export:
  - `default_providers(names=("lrclib","netease","kugou"))`
  - `fetch_lyrics(query, providers=None, timeout=8.0) -> FetchResult`
  - Behaviour: for each provider, try `query_variants` (stop at the first hit). Return the first "found"/"instrumental". If none is found and any provider errored, return "error" with collected errors; else "not_found". Log at INFO which provider hit.
- Tests:
  - Parser unit tests for every format with fixtures. Include a real KRC base64 sample captured live, and a real yrc snippet.
  - Provider tests with fake http (canned JSON fixtures captured from live responses).
  - `test_chain.py`: (1) LRCLIB hit, so netease is never called; (2) LRCLIB raises/errors and NetEase hits; (3) all miss gives not_found; (4) error+miss gives error.
  - Live test: 3 songs (Rick Astley – Never Gonna Give You Up; Queen – Bohemian Rhapsody; Daft Punk – Get Lucky), checking that each of the 3 providers individually returns found.
- `scripts/verify_providers.py`: run live queries per provider and print a table: provider, song, status, word_synced, line count, ms.
- Done when `PYTHONPATH=daemon python3 -m unittest tests.test_lrc tests.test_query tests.test_providers tests.test_chain -v` passes and `TASKBAR_LYRICS_LIVE=1 PYTHONPATH=daemon python3 -m unittest tests.live.test_live_providers -v` passes (add `tests/live/__init__.py`). Report the verify_providers table.

### Subagent B spec — MPRIS daemon, clock, sync, cache, IPC
Files: `config.py`, `clock.py`, `sync.py`, `mpris.py`, `cache.py`, `ipc.py`, `daemon.py`, `__main__.py`, `scripts/mock_mpris.py`, `scripts/lyrics_state.py`, `tests/test_clock.py`, `test_sync.py`, `test_cache.py`, `test_mpris_select.py`, `tests/integration/test_daemon_ipc.py`, fixtures prefixed `b_`. Import providers only through `from .providers import fetch_lyrics` and `from .query import build_query`, because A writes those in parallel. Until they exist, test with `--fixture`.
- Use dbus-python with `DBusGMainLoop(set_as_default=True)` and a GLib main loop. Do HTTP in a `ThreadPoolExecutor(max_workers=2)` and deliver results with `GLib.idle_add`. Discard results whose track key no longer matches.
- `config.py`: read `~/.config/taskbar-lyrics/config.json` (optional) with defaults `{"offset_ms":0,"providers":["lrclib","netease","kugou"],"negative_ttl_hours":24,"ignore_players":["playerctld"],"fetch_timeout":8}`.
- `clock.py` `PlaybackClock(now=time.monotonic)`:
  - `set(position, playing, rate)`, `position()`, `anchor()` returning `(pos, mono)`.
  - `correct(sampled_pos)`: adopt only if |drift| > 0.15 s; return whether it was adopted.
  - Clamp to [0, length] when length > 0.
- `mpris.py`:
  - Track all `org.mpris.MediaPlayer2.*` names except ignored ones, using ListNames + NameOwnerChanged. Map unique name to player.
  - Use global `add_signal_receiver` for `PropertiesChanged` (path `/org/mpris/MediaPlayer2`, sender_keyword) and `Seeked`.
  - When a player appears, async `GetAll('org.mpris.MediaPlayer2.Player')`. Convert dbus types to plain Python.
  - `PlayerInfo{bus_name, unique, short_name, status, metadata{trackid,artist,title,album,length_s,url}, rate, last_playing_ts, last_change_ts}`.
  - Pure function `select_active(players)`: the most recent `last_playing_ts` among Playing players; else the most recently changed Paused one; else None.
  - `request_position(player, cb)` via async Properties.Get. Position is not in PropertiesChanged, so re-query on track change (after 150 ms), on status change, and every 3 s while playing (resync via `clock.correct`). Seeked sets the clock immediately.
- `sync.py`:
  - `effective_end`, `sung_chars`, `line_progress` as in the contract.
  - `find_line_index(lyrics, pos)` via bisect_right on starts, minus 1.
  - `build_state(...) -> dict` per the protocol. Apply `offset_ms` to the position.
- `cache.py` `LyricsCache(root=~/.cache/taskbar-lyrics, negative_ttl=86400, now=time.time)`:
  - Files at `root/lyrics/<cache_key>.json` = `{"v":1,"query","status","provider","lyrics","fetched_at"}`.
  - found/instrumental never expire; not_found expires after the TTL; **errors are not cached**.
  - Atomic write (tmp + os.replace). Ignore/delete corrupt files. `invalidate(query)`.
- `ipc.py`: `LyricsService(dbus.service.Object)` per the protocol, using `dbus.service.BusName(name, bus, do_not_queue=True)`. If the name is taken, log an error and exit with code 1.
- `daemon.py` `LyricsDaemon`:
  - On active player/track change: build the query, emit loading, check the cache, otherwise submit the fetch.
  - On error: retry the same track with backoff 15/30/60/120 s.
  - Tick timer `GLib.timeout_add(33)` only while Playing and lyrics are found. Recompute line_index and emit on change. Remove the timer when paused/stopped.
  - Handle the player vanishing (NoPlayer) and rate changes.
  - Log track changes and provider hits at INFO to stderr (it goes to the journal).
- `__main__.py` CLI: `python3 -m taskbar_lyrics [-v] [--cache-dir D] [--config F] [--fixture FILE.lrc] [--no-network]`. `--fixture` makes every lookup return `parse_lrc(fixture)`. Handle SIGTERM/SIGINT with a clean exit 0.
- `scripts/mock_mpris.py`: a dbus-python MPRIS player.
  - Args: `--name taskbarlyricsmock --artist --title --album --length 213.5 --start-pos 15 --pause-after N --quit-after N`.
  - Implements Properties Get/GetAll/Set plus the PropertiesChanged signal, Player methods Play/Pause/PlayPause/Stop/Seek/SetPosition, the Seeked signal, Position from its own clock, and Rate 1.0.
- `scripts/lyrics_state.py`: print GetState, or `--watch` to print each StateChanged.
- Tests:
  - Unit tests for clock, sync math: line-only progress, word-level progress, gap cap, before the first line, empty lines.
  - Cache: TTL with a fake `now`; error results are not written.
  - `select_active`.
  - Integration (`TASKBAR_LYRICS_DBUS_TEST=1`, run under `dbus-run-session`): start mock_mpris and the daemon (`--fixture tests/fixtures/b_song.lrc --cache-dir <tmp>`) as subprocesses. A client subscribes to StateChanged and asserts: lyrics_status found, line_index increases over ~4 s, the line text matches the fixture, `Pause()` on the mock gives status Paused, and killing the mock gives NoPlayer.
- Done when the unit tests pass and `dbus-run-session -- env TASKBAR_LYRICS_DBUS_TEST=1 PYTHONPATH=daemon python3 -m unittest tests.integration.test_daemon_ipc -v` passes.

### Subagent C spec — Cinnamon applet (`applet/taskbar-lyrics@local/`, `tests/js/`)
- `metadata.json`: `{"uuid":"taskbar-lyrics@local","name":"Taskbar Lyrics","description":"Shows the current synced lyric line of the playing song","version":"1.0","icon":"audio-x-generic","max-instances":1,"cinnamon-version":["5.4","5.6","5.8","6.0","6.2","6.4","6.6"]}`
- `highlight.js`: top-level functions plus a final line `module.exports = { clamp, effectivePosition, effectiveEnd, sungChars, lineProgress, escapeMarkup, parseColor, buildMarkup };` (it **must start at column 0**).
  - Math is identical to the contract. Count code points with `Array.from`.
  - `parseColor("rgb(r,g,b)"|"rgba(r,g,b,a)"|"#rrggbb") -> {hex, alpha}`.
  - `buildMarkup(text, sungFloat, sung, unsung)`: chars before floor(sungFloat) get `<span foreground="#..." fgalpha="N">` with sung color. The partially sung char gets a color linearly blended between unsung and sung by the fractional part. The rest gets unsung color/alpha. fgalpha is an integer from 1 to 65535. Escape `& < > " '`.
- `settings-schema.json`, with keys:
  - `max-width` (spinbutton, 100–1200, default 450, units px)
  - `sung-color` (colorchooser, default `rgb(255,255,255)`)
  - `unsung-color` (default `rgba(255,255,255,0.45)`)
  - `animation-ms` (spinbutton 0–1000, default 280)
  - `overflow-mode` (combobox: marquee|truncate, default marquee)
  - `hide-when-paused` (switch, default true)
  - `font-size` (spinbutton pt 0=theme default)
  - `bold` (switch, default true)
- `stylesheet.css`: `.taskbar-lyrics-box`, `.taskbar-lyrics-label`, `.taskbar-lyrics-placeholder` (light padding, no colors; colors come via markup).
- `applet.js`: `class TaskbarLyricsApplet extends Applet.Applet` and `function main(metadata, orientation, panelHeight, instanceId)`.
  - Imports `imports.gi.{St,Clutter,Gio,GLib,Pango}`, `imports.ui.applet`, `imports.ui.settings`, `imports.ui.popupMenu`, and `const Highlight = require('./highlight');`.
  - Layout: `this._clip = new St.Widget({clip_to_allocation:true, layout_manager:new Clutter.BinLayout(), y_expand:true})` added to `this.actor`. Two St.Labels are stacked in it (current and incoming) with `y_align CENTER`, `x_align START`.
  - Text goes through `label.clutter_text.set_markup()`. Set ellipsize NONE in marquee mode, END in truncate mode.
  - D-Bus:
    - `Gio.bus_watch_name(SESSION, 'org.taskbarlyrics.Daemon', ...)`. On appear, call `GetState` async with `Gio.DBus.session.call(..., (conn,res)=>{ if destroyed return; ...call_finish })`. On vanish, clear and hide.
    - `Gio.DBus.session.signal_subscribe(null,'org.taskbarlyrics.Daemon1','StateChanged','/org/taskbarlyrics/Daemon',null,Gio.DBusSignalFlags.NONE, cb)`.
  - State handling:
    - If `line_index` or track changed, run the slide transition. The old label eases `{translation_y: -h, opacity:0, duration, mode: Clutter.AnimationMode.EASE_OUT_QUAD, onComplete}`. The new label starts at `translation_y = +h, opacity 0` and eases to `0/255`. Use the opposite direction if the index decreased. `h` is the clip height, or 24 if that is 0. Call `remove_all_transitions()` before starting a new transition.
    - Width: ease the clip width to `min(natural width, max-width)` over the same duration.
    - `line_index` -1 or empty text shows a dim "♪".
    - lyrics_status not found/none/error/instrumental, NoPlayer, Stopped, or Paused (with hide-when-paused) all fade out and then `this.actor.hide()`. Playing with lyrics found does `show()` + fade in.
    - Tooltip: `Artist — Title · provider`.
  - Karaoke: a `GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, ...)` loop runs only while Playing with a line. It computes the position via `Highlight.effectivePosition(state, GLib.get_monotonic_time()/1e6)` and `sungChars`, then calls `set_markup` only when the quantized value `Math.floor(sung*4)` changes. In marquee mode, when natural width > max-width, set `label.translation_x = -(natW - maxW) * clamp(progress*1.15 - 0.05, 0, 1)`.
  - Context menu: "Refetch lyrics" calls `Refetch`. Panel edit mode (`global.settings` `changed::panel-edit-mode`) shows the placeholder "♪ Taskbar Lyrics" so the applet can be moved.
  - Vertical panels: show only "♪".
  - Safety for zero Gjs-CRITICAL:
    - Keep a `this._destroyed` flag checked in every async callback, ease onComplete, and timer.
    - Store every source id, signal id, watch id, and settings binding. In `on_applet_removed_from_panel` remove timers (`GLib.source_remove` only if id > 0), `signal_unsubscribe`, `bus_unwatch_name`, disconnect global.settings, `this.settings.finalize()`, and `remove_all_transitions()` before destroying labels.
    - Timers return `GLib.SOURCE_REMOVE`/`GLib.SOURCE_CONTINUE` explicitly.
    - Wrap handlers in try/catch with `global.logError('[taskbar-lyrics] ...')`.
- `tests/js/test_highlight.js` (cjs): load highlight.js via `Gio.File...load_contents` and `new Function('module','exports',src)`. Assert word and line progress values, the gap cap, parseColor, and that markup escaping is valid. Validate markup with `imports.gi.Pango.parse_markup(markup, -1, '')` and exit non-zero on failure (`imports.system.exit(1)`).
- `tests/js/check_syntax.js` (cjs): for each .js in the applet dir, `new Function('require','exports','module','__meta','__dirname','__filename', src)` (parse only) and print OK/FAIL. Also JSON.parse metadata.json and settings-schema.json.
- Done when `cjs tests/js/test_highlight.js` and `cjs tests/js/check_syntax.js` exit 0. Do NOT touch gsettings or install anything.
