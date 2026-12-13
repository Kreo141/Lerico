from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple

import dbus
from gi.repository import GLib

from .art import ArtCache
from .cache import LyricsCache
from .clock import PlaybackClock
from .config import Config, DEFAULT_PROVIDERS
from .ipc import LyricsService
from .models import FetchResult, Line, Lyrics, TrackQuery, Word
from .mpris import MprisWatcher, PlayerInfo, select_active
from .sync import build_state, find_line_index

logger = logging.getLogger(__name__)

BACKOFF_SECONDS = (15, 30, 60, 120)
TICK_INTERVAL_MS = 33
RESYNC_INTERVAL_MS = 3000
TRACK_POS_DELAY_MS = 150

_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
_LRC_TAG_RE = re.compile(r"^\[([a-zA-Z]+):(.*)\]$")
_WORD_TIME_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?>")


def _parse_ts(minutes: str, seconds: str, frac: Optional[str]) -> float:
    m = int(minutes)
    s = int(seconds)
    if not frac:
        return m * 60.0 + s
    if len(frac) == 1:
        ms_frac = int(frac) * 0.1
    elif len(frac) == 2:
        ms_frac = int(frac) * 0.01
    else:
        ms_frac = int(frac[:3]) * 0.001
    return m * 60.0 + s + ms_frac


def _fallback_parse_lrc(text: str, provider: str = "fixture") -> Lyrics:
    """Minimal LRC parser used only in --fixture mode if lrc.py is not yet present."""
    offset_s = 0.0
    entries: List[Line] = []

    for raw_line in text.splitlines():
        line = raw_line.replace("\r", "").rstrip()
        if not line.strip():
            continue

        tag_match = _LRC_TAG_RE.match(line.strip())
        if tag_match and not _LRC_TIME_RE.match(line.strip()):
            tag_name = tag_match.group(1).lower()
            tag_val = tag_match.group(2).strip()
            if tag_name == "offset":
                try:
                    offset_s = int(tag_val) / 1000.0
                except ValueError:
                    pass
            continue

        matches = list(_LRC_TIME_RE.finditer(line))
        if not matches:
            continue

        lyric_body = _LRC_TIME_RE.sub("", line).rstrip()
        word_matches = list(_WORD_TIME_RE.finditer(lyric_body))

        for m in matches:
            start = _parse_ts(m.group(1), m.group(2), m.group(3)) - offset_s
            words: List[Word] = []
            if word_matches:
                # Extract word segments following each <mm:ss.xx> tag
                segments: List[Tuple[float, str]] = []
                for idx, wm in enumerate(word_matches):
                    w_start = _parse_ts(wm.group(1), wm.group(2), wm.group(3)) - offset_s
                    seg_start = wm.end()
                    seg_end = (
                        word_matches[idx + 1].start()
                        if idx + 1 < len(word_matches)
                        else len(lyric_body)
                    )
                    seg_text = lyric_body[seg_start:seg_end]
                    segments.append((w_start, seg_text))
                for idx, (w_start, seg_text) in enumerate(segments):
                    if idx + 1 < len(segments):
                        w_end = segments[idx + 1][0]
                    else:
                        w_end = w_start + 1.0
                    if seg_text:
                        words.append(Word(start=w_start, end=w_end, text=seg_text))
                plain_text = "".join(w.text for w in words)
            else:
                plain_text = lyric_body

            entries.append(Line(start=start, text=plain_text, words=words))

    entries.sort(key=lambda ln: ln.start)
    # Fix trailing word end timestamps against next line start if available
    for idx, ln in enumerate(entries):
        if ln.words and idx + 1 < len(entries):
            last_w = ln.words[-1]
            if last_w.end == last_w.start + 1.0 and entries[idx + 1].start > last_w.start:
                last_w.end = entries[idx + 1].start

    non_empty = [ln for ln in entries if ln.text]
    word_synced = bool(non_empty) and (
        sum(1 for ln in non_empty if ln.words) >= 0.5 * len(non_empty)
    )
    return Lyrics(lines=entries, provider=provider, word_synced=word_synced)


def _build_query_safe(
    artist: str,
    title: str,
    album: str,
    length_us: int,
    allow_fallback: bool = False,
) -> TrackQuery:
    try:
        from .query import build_query

        return build_query(artist, title, album, length_us)
    except ImportError:
        if not allow_fallback:
            raise
        duration = float(length_us) / 1_000_000.0 if length_us > 0 else 0.0
        return TrackQuery(artist=artist, title=title, album=album, duration=duration)


def _load_fixture_lrc(path: Path) -> Lyrics:
    text = path.read_text(encoding="utf-8")
    try:
        from .lrc import parse_lrc

        lyrics = parse_lrc(text, provider="fixture")
        if not lyrics.provider:
            lyrics.provider = "fixture"
        return lyrics
    except ImportError:
        return _fallback_parse_lrc(text, provider="fixture")


def _fetch_via_providers(
    query: TrackQuery, providers: List[str], timeout: float
) -> FetchResult:
    from .providers import default_providers, fetch_lyrics

    provider_objs = default_providers(providers) if providers else None
    return fetch_lyrics(query, providers=provider_objs, timeout=timeout)


class LyricsDaemon:
    """Coordinates MPRIS player tracking, playback clock, lyrics fetching, caching, and D-Bus IPC."""

    def __init__(
        self,
        *,
        bus: dbus.Bus,
        config: Config,
        cache: LyricsCache,
        fixture_path: Optional[Path] = None,
        no_network: bool = False,
    ) -> None:
        self._bus = bus
        self._config = config
        self._cache = cache
        self._fixture_path = fixture_path
        self._no_network = no_network

        self._clock = PlaybackClock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="lyrics-fetch")
        self._art_cache = ArtCache(root=Path(cache.root) / "art")

        self._active_bus_name: Optional[str] = None
        self._active_track_sig: Optional[Tuple[str, str, str, str, int]] = None
        self._current_query: Optional[TrackQuery] = None
        self._current_track_key: Optional[str] = None
        self._fetch_gen: int = 0
        self._art_url: str = ""
        self._art_path: str = ""
        self._accent_color: str = ""
        self._art_gen: int = 0

        self._status: str = "NoPlayer"
        self._player_name: str = ""
        self._rate: float = 1.0
        self._lyrics_status: str = "none"
        self._provider: str = ""
        self._lyrics: Optional[Lyrics] = None
        self._last_line_index: int = -1
        self._seq: int = 0
        self._retry_attempt: int = 0

        self._tick_timer_id: int = 0
        self._resync_timer_id: int = 0
        self._track_pos_timer_id: int = 0
        self._retry_timer_id: int = 0

        self._fixture_lyrics: Optional[Lyrics] = None
        if self._fixture_path is not None:
            self._fixture_lyrics = _load_fixture_lrc(self._fixture_path)

        self._service = LyricsService(
            bus=self._bus,
            get_state_fn=self.get_state,
            refetch_fn=self.refetch,
            command_fn=self.handle_command,
        )
        self._watcher = MprisWatcher(
            bus=self._bus,
            ignore_players=self._config.ignore_players,
            on_update=self._on_mpris_update,
            on_seeked=self._on_mpris_seeked,
            on_removed=self._on_mpris_removed,
        )

    def start(self) -> None:
        """Start watching MPRIS players on D-Bus."""
        self._watcher.start()

    def stop(self) -> None:
        """Stop timers, MPRIS watcher, and background executor."""
        self._cancel_tick_timer()
        self._cancel_resync_timer()
        self._cancel_track_pos_timer()
        self._cancel_retry_timer()
        self._watcher.stop()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def get_state(self) -> Dict[str, Any]:
        """Return the current state dictionary matching PROTOCOL.md."""
        anchor_pos, anchor_mono = self._clock.anchor()
        return build_state(
            seq=self._seq,
            status=self._status,
            player=self._player_name,
            track=self._current_query,
            lyrics_status=self._lyrics_status,
            provider=self._provider,
            lyrics=self._lyrics,
            anchor_pos=anchor_pos,
            anchor_monotonic=anchor_mono,
            current_pos=self._clock.position(),
            rate=self._rate,
            offset_ms=self._config.offset_ms,
            art_path=self._art_path,
            accent_color=self._accent_color,
        )

    def handle_command(self, payload: Dict[str, Any]) -> bool:
        """Handle an IPC control command payload."""
        if not isinstance(payload, dict):
            return False
        if payload.get("action") == "seek" and "position_ms" in payload:
            raw_pos = payload["position_ms"]
            if isinstance(raw_pos, bool):
                return False
            try:
                pos_ms = float(raw_pos)
            except (TypeError, ValueError):
                return False
            if not math.isfinite(pos_ms):
                return False

            target_ms = max(0.0, pos_ms - self._config.offset_ms)
            active_player = (
                self._watcher.players.get(self._active_bus_name)
                if self._active_bus_name is not None
                else None
            )
            if active_player is None:
                active_player = select_active(self._watcher.players.values())
            if active_player is None:
                return False

            if self._watcher.set_position(active_player, int(round(target_ms * 1000.0))):
                self._clock.set(
                    target_ms / 1000.0,
                    playing=(self._status == "Playing"),
                    rate=self._rate,
                    length=active_player.metadata.length_s,
                )
                self._recompute_line_index()
                self._emit_state()
                return True
        return False

    def refetch(self) -> bool:
        """Drop cache entry for the active track and trigger a fresh lookup."""
        if self._current_query is None or (
            not self._current_query.title and not self._current_query.artist
        ):
            return False

        self._cache.invalidate(self._current_query)
        self._cancel_retry_timer()
        self._retry_attempt = 0
        self._fetch_gen += 1

        if self._fixture_path is not None:
            self._fixture_lyrics = _load_fixture_lrc(self._fixture_path)
            self._lyrics = self._fixture_lyrics
            self._lyrics_status = "found"
            self._provider = "fixture"
            self._recompute_line_index()
            self._update_timers()
            self._emit_state()
            return True

        if self._no_network:
            self._lyrics = None
            self._lyrics_status = "not_found"
            self._provider = ""
            self._last_line_index = -1
            self._update_timers()
            self._emit_state()
            return True

        self._lyrics = None
        self._lyrics_status = "loading"
        self._provider = ""
        self._last_line_index = -1
        self._update_timers()
        self._emit_state()

        if self._current_track_key is not None:
            self._submit_fetch(self._current_query, self._current_track_key, self._fetch_gen)
        return True

    def _emit_state(self) -> None:
        self._seq += 1
        state = self.get_state()
        self._service.emit_state(state)

    def _recompute_line_index(self) -> int:
        if self._lyrics_status != "found" or self._lyrics is None:
            self._last_line_index = -1
            return -1
        pos = self._clock.position() + self._config.offset_seconds
        self._last_line_index = find_line_index(self._lyrics, pos)
        return self._last_line_index

    def _cancel_tick_timer(self) -> None:
        if self._tick_timer_id > 0:
            GLib.source_remove(self._tick_timer_id)
            self._tick_timer_id = 0

    def _cancel_resync_timer(self) -> None:
        if self._resync_timer_id > 0:
            GLib.source_remove(self._resync_timer_id)
            self._resync_timer_id = 0

    def _cancel_track_pos_timer(self) -> None:
        if self._track_pos_timer_id > 0:
            GLib.source_remove(self._track_pos_timer_id)
            self._track_pos_timer_id = 0

    def _cancel_retry_timer(self) -> None:
        if self._retry_timer_id > 0:
            GLib.source_remove(self._retry_timer_id)
            self._retry_timer_id = 0

    def _update_timers(self) -> None:
        want_tick = (
            self._status == "Playing"
            and self._lyrics_status == "found"
            and self._lyrics is not None
        )
        if want_tick and self._tick_timer_id == 0:
            self._tick_timer_id = GLib.timeout_add(TICK_INTERVAL_MS, self._on_tick)
        elif not want_tick:
            self._cancel_tick_timer()

        want_resync = self._status == "Playing" and self._active_bus_name is not None
        if want_resync and self._resync_timer_id == 0:
            self._resync_timer_id = GLib.timeout_add(RESYNC_INTERVAL_MS, self._on_resync_timer)
        elif not want_resync:
            self._cancel_resync_timer()

    def _on_tick(self) -> bool:
        if (
            self._status != "Playing"
            or self._lyrics_status != "found"
            or self._lyrics is None
        ):
            self._tick_timer_id = 0
            return GLib.SOURCE_REMOVE

        pos = self._clock.position() + self._config.offset_seconds
        new_idx = find_line_index(self._lyrics, pos)
        if new_idx != self._last_line_index:
            self._last_line_index = new_idx
            self._emit_state()
        return GLib.SOURCE_CONTINUE

    def _on_resync_timer(self) -> bool:
        if self._status != "Playing" or self._active_bus_name is None:
            self._resync_timer_id = 0
            return GLib.SOURCE_REMOVE
        player = self._watcher.players.get(self._active_bus_name)
        if player is not None:
            self._request_active_position(player)
        return GLib.SOURCE_CONTINUE

    def _schedule_track_pos_query(self, bus_name: str, track_sig: Tuple[str, str, str, str, int]) -> None:
        self._cancel_track_pos_timer()
        self._track_pos_timer_id = GLib.timeout_add(
            TRACK_POS_DELAY_MS,
            self._on_track_pos_timer,
            bus_name,
            track_sig,
        )

    def _on_track_pos_timer(
        self, bus_name: str, track_sig: Tuple[str, str, str, str, int]
    ) -> bool:
        self._track_pos_timer_id = 0
        if bus_name != self._active_bus_name or track_sig != self._active_track_sig:
            return GLib.SOURCE_REMOVE
        player = self._watcher.players.get(bus_name)
        if player is not None:
            self._request_active_position(player)
        return GLib.SOURCE_REMOVE

    def _request_active_position(self, player: PlayerInfo) -> None:
        bus_name = player.bus_name
        track_sig = self._active_track_sig
        self._watcher.request_position(
            player,
            lambda pos: self._on_position_reply(bus_name, track_sig, pos),
        )

    def _on_position_reply(
        self,
        bus_name: str,
        track_sig: Optional[Tuple[str, str, str, str, int]],
        pos_s: Optional[float],
    ) -> None:
        if pos_s is None:
            return
        if bus_name != self._active_bus_name or track_sig != self._active_track_sig:
            return
        if self._clock.correct(pos_s):
            self._recompute_line_index()
            self._emit_state()

    def _on_mpris_removed(self, player: PlayerInfo) -> None:
        self._on_mpris_update(player, set(), None)

    def _on_mpris_seeked(self, player: PlayerInfo, pos_s: float) -> None:
        active = select_active(self._watcher.players.values())
        if active is None or player.bus_name != active.bus_name:
            return
        self._clock.set(
            pos_s,
            active.status == "Playing",
            active.rate,
            length=active.metadata.length_s,
        )
        self._recompute_line_index()
        self._emit_state()

    def _on_mpris_update(
        self,
        player: PlayerInfo,
        changed_keys: Set[str],
        initial_pos: Optional[float],
    ) -> None:
        active = select_active(self._watcher.players.values())
        if active is None:
            if self._watcher.players:
                stopped = max(
                    self._watcher.players.values(),
                    key=lambda p: p.last_change_ts,
                )
                new_status = "Stopped"
                new_player_name = stopped.short_name
            else:
                new_status = "NoPlayer"
                new_player_name = ""

            changed_to_inactive = (
                self._active_bus_name is not None
                or self._status != new_status
                or self._player_name != new_player_name
            )
            if changed_to_inactive:
                self._active_bus_name = None
                self._active_track_sig = None
                self._current_query = None
                self._current_track_key = None
                self._fetch_gen += 1
                self._cancel_retry_timer()
                self._cancel_track_pos_timer()
                self._lyrics = None
                self._lyrics_status = "none"
                self._provider = ""
                self._last_line_index = -1
                self._status = new_status
                self._player_name = new_player_name
                self._rate = 1.0
                self._clock.set(0.0, False, 1.0, length=0.0)
                self._reset_and_resolve_art("")
                self._update_timers()
                self._emit_state()
            return

        player_changed = active.bus_name != self._active_bus_name
        meta = active.metadata
        track_sig = (
            meta.trackid,
            meta.artist,
            meta.title,
            meta.album,
            round(meta.length_s),
        )
        track_changed = player_changed or (track_sig != self._active_track_sig)
        status_changed = player_changed or (active.status != self._status)
        rate_changed = player_changed or (abs(active.rate - self._rate) > 1e-6)

        if track_changed:
            self._active_bus_name = active.bus_name
            self._active_track_sig = track_sig
            self._player_name = active.short_name
            self._status = active.status
            self._rate = active.rate
            self._cancel_retry_timer()
            self._cancel_track_pos_timer()
            self._retry_attempt = 0

            start_pos = initial_pos if (initial_pos is not None and player is active) else 0.0
            self._clock.set(
                start_pos,
                active.status == "Playing",
                active.rate,
                length=meta.length_s,
            )
            self._reset_and_resolve_art(meta.art_url)
            self._handle_track_change(active)
            self._schedule_track_pos_query(active.bus_name, track_sig)
            self._update_timers()
            return

        if player is not active:
            return

        need_emit = False
        if meta.art_url != self._art_url:
            self._reset_and_resolve_art(meta.art_url)
            need_emit = True
        if initial_pos is not None:
            if self._clock.correct(initial_pos):
                need_emit = True

        if status_changed or rate_changed:
            cur_pos = self._clock.position()
            self._clock.set(
                cur_pos,
                active.status == "Playing",
                active.rate,
                length=meta.length_s,
            )
            self._status = active.status
            self._rate = active.rate
            self._update_timers()
            need_emit = True
            if status_changed:
                self._request_active_position(active)

        if need_emit:
            self._recompute_line_index()
            self._emit_state()

    def _handle_track_change(self, active: PlayerInfo) -> None:
        meta = active.metadata
        if not meta.title and not meta.artist:
            self._current_query = None
            self._current_track_key = None
            self._fetch_gen += 1
            self._lyrics = None
            self._lyrics_status = "none"
            self._provider = ""
            self._last_line_index = -1
            self._emit_state()
            return

        query = _build_query_safe(
            meta.artist,
            meta.title,
            meta.album,
            meta.length_us,
            allow_fallback=self._fixture_path is not None,
        )
        self._current_query = query
        self._current_track_key = query.cache_key()
        self._fetch_gen += 1
        logger.info(
            "Track changed [%s]: %s - %s (%.1fs)",
            active.short_name,
            query.artist,
            query.title,
            query.duration,
        )

        if self._fixture_path is not None:
            if self._fixture_lyrics is None:
                self._fixture_lyrics = _load_fixture_lrc(self._fixture_path)
            self._lyrics = self._fixture_lyrics
            self._lyrics_status = "found"
            self._provider = "fixture"
            self._recompute_line_index()
            self._update_timers()
            self._emit_state()
            return

        cached = self._cache.get(query)
        if cached is not None:
            self._apply_fetch_result(query, cached, from_cache=True)
            return

        if self._no_network:
            self._lyrics = None
            self._lyrics_status = "not_found"
            self._provider = ""
            self._last_line_index = -1
            self._update_timers()
            self._emit_state()
            return

        self._lyrics = None
        self._lyrics_status = "loading"
        self._provider = ""
        self._last_line_index = -1
        self._update_timers()
        self._emit_state()
        self._submit_fetch(query, self._current_track_key, self._fetch_gen)

    def _submit_fetch(self, query: TrackQuery, track_key: str, gen: int) -> None:
        providers = list(self._config.providers)
        timeout = self._config.fetch_timeout

        def _worker() -> None:
            try:
                result = _fetch_via_providers(query, providers, timeout)
            except Exception as exc:
                logger.exception("Unexpected error fetching lyrics: %s", exc)
                result = FetchResult(status="error", errors=[str(exc)])
            GLib.idle_add(self._on_fetch_complete, query, track_key, gen, result)

        self._executor.submit(_worker)

    def _on_fetch_complete(
        self,
        query: TrackQuery,
        track_key: str,
        gen: int,
        result: FetchResult,
    ) -> bool:
        if track_key != self._current_track_key or gen != self._fetch_gen:
            return GLib.SOURCE_REMOVE

        if result.status in ("found", "instrumental", "not_found"):
            self._cache.put(query, result)

        self._apply_fetch_result(query, result, from_cache=False)
        return GLib.SOURCE_REMOVE

    def _apply_fetch_result(
        self,
        query: TrackQuery,
        result: FetchResult,
        *,
        from_cache: bool,
    ) -> None:
        if result.status == "found" and result.lyrics is not None:
            self._retry_attempt = 0
            self._lyrics = result.lyrics
            self._lyrics_status = "found"
            self._provider = result.provider or result.lyrics.provider or ""
            logger.info(
                "Lyrics hit [%s]%s: %s - %s (%d lines, word_synced=%s)",
                self._provider,
                " (cache)" if from_cache else "",
                query.artist,
                query.title,
                len(self._lyrics.lines),
                self._lyrics.word_synced,
            )
            self._recompute_line_index()
            self._update_timers()
            self._emit_state()
            return

        if result.status == "instrumental":
            self._retry_attempt = 0
            self._lyrics = None
            self._lyrics_status = "instrumental"
            self._provider = result.provider or ""
            self._last_line_index = -1
            logger.info(
                "Lyrics instrumental [%s]%s: %s - %s",
                self._provider,
                " (cache)" if from_cache else "",
                query.artist,
                query.title,
            )
            self._update_timers()
            self._emit_state()
            return

        if result.status == "not_found":
            self._retry_attempt = 0
            self._lyrics = None
            self._lyrics_status = "not_found"
            self._provider = ""
            self._last_line_index = -1
            logger.info(
                "Lyrics not found%s: %s - %s",
                " (cache)" if from_cache else "",
                query.artist,
                query.title,
            )
            self._update_timers()
            self._emit_state()
            return

        # Error: never cached, schedule retry with backoff
        self._lyrics = None
        self._lyrics_status = "error"
        self._provider = ""
        self._last_line_index = -1
        self._update_timers()
        self._emit_state()

        delay = BACKOFF_SECONDS[min(self._retry_attempt, len(BACKOFF_SECONDS) - 1)]
        self._retry_attempt += 1
        logger.warning(
            "Lyrics fetch error for %s - %s (%s); retrying in %ds",
            query.artist,
            query.title,
            "; ".join(result.errors) if result.errors else "unknown error",
            delay,
        )
        self._cancel_retry_timer()
        self._retry_timer_id = GLib.timeout_add_seconds(
            delay,
            self._on_retry_timer,
            query,
            self._current_track_key,
            self._fetch_gen,
        )

    def _on_retry_timer(
        self, query: TrackQuery, track_key: Optional[str], gen: int
    ) -> bool:
        self._retry_timer_id = 0
        if (
            track_key is None
            or track_key != self._current_track_key
            or gen != self._fetch_gen
            or self._no_network
            or self._fixture_path is not None
        ):
            return GLib.SOURCE_REMOVE

        self._lyrics_status = "loading"
        self._emit_state()
        self._submit_fetch(query, track_key, gen)
        return GLib.SOURCE_REMOVE

    def _reset_and_resolve_art(self, art_url: str) -> None:
        self._art_url = art_url
        self._art_path = ""
        self._accent_color = ""
        self._art_gen += 1
        if not art_url:
            return
        gen = self._art_gen

        def _worker() -> None:
            local_path, accent = self._art_cache.resolve(art_url)
            GLib.idle_add(self._on_art_resolved, gen, art_url, local_path, accent)

        self._executor.submit(_worker)

    def _on_art_resolved(
        self, gen: int, art_url: str, local_path: str, accent: str
    ) -> bool:
        if gen != self._art_gen or art_url != self._art_url:
            return GLib.SOURCE_REMOVE
        self._art_path = local_path
        self._accent_color = accent
        self._emit_state()
        return GLib.SOURCE_REMOVE
