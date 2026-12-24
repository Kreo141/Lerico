from __future__ import annotations

import argparse
import json
import math
import signal
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .highlight import (
    build_pango_markup,
    clamp,
    effective_position,
    escape_markup,
    focus_colors,
    line_progress_dict,
    parse_color,
    sung_chars_dict,
)

DEFAULT_MAX_CHARS = 48
DEFAULT_ICON = "♪"
DEFAULT_TICK_MS = 120
DEFAULT_SUNG_COLOR = "rgb(255,255,255)"
DEFAULT_UNSUNG_COLOR = "rgba(255,255,255,0.45)"


def _to_fgalpha(alpha: float) -> int:
    return int(clamp(round(clamp(alpha, 0.0, 1.0) * 65535.0), 1, 65535))


def _accent_icon_markup(icon: str, colors: Dict[str, str], accent_tint: bool) -> str:
    if not icon:
        return ""
    escaped = escape_markup(icon)
    if not accent_tint:
        return escaped
    accent_hex, accent_alpha = parse_color(colors.get("accent", "#f9f7f4"))
    return f'<span foreground="{accent_hex}" fgalpha="{_to_fgalpha(accent_alpha)}">{escaped}</span>'


def slice_marquee_text(text: str, max_chars: int, progress: float) -> Tuple[str, int]:
    """Return a marquee window (sliced_text, char_offset) for Unicode text."""
    if not text or max_chars <= 0 or len(text) <= max_chars:
        return text, 0
    overflow = len(text) - max_chars
    p = clamp(progress if math.isfinite(progress) else 0.0, 0.0, 1.0)
    offset = int(round(overflow * p))
    offset = max(0, min(overflow, offset))
    return text[offset : offset + max_chars], offset


def truncate_text(text: str, max_chars: int) -> Tuple[str, int]:
    """Truncate text with an ellipsis when exceeding max_chars; returns (visible, offset)."""
    if not text or max_chars <= 0 or len(text) <= max_chars:
        return text, 0
    if max_chars == 1:
        return "…", 0
    return text[: max_chars - 1] + "…", 0


def _track_label(state: Optional[Dict[str, Any]]) -> str:
    if not isinstance(state, dict):
        return ""
    track = state.get("track")
    if not isinstance(track, dict):
        return ""
    title = str(track.get("title") or "").strip()
    artist = str(track.get("artist") or "").strip()
    if title and artist:
        return f"{title} — {artist}"
    return title or artist


def _build_tooltip(
    state: Optional[Dict[str, Any]],
    *,
    daemon_available: bool,
    status: str,
    lyrics_status: str,
    escape: bool = True,
) -> str:
    if not daemon_available:
        raw = "Lerico — Daemon not running"
    else:
        track = _track_label(state)
        if status == "NoPlayer":
            raw = "Lerico — Waiting for player"
        elif status == "Stopped":
            raw = f"Lerico — Stopped: {track}" if track else "Lerico — Stopped"
        elif lyrics_status == "loading":
            raw = f"Lerico — Loading lyrics: {track}" if track else "Lerico — Loading lyrics"
        elif lyrics_status == "instrumental":
            raw = f"Lerico — Instrumental: {track}" if track else "Lerico — Instrumental"
        elif lyrics_status == "not_found":
            raw = f"Lerico — Lyrics not found: {track}" if track else "Lerico — Lyrics not found"
        elif lyrics_status == "error":
            raw = f"Lerico — Lyrics error: {track}" if track else "Lerico — Lyrics error"
        elif status == "Paused":
            raw = f"Lerico — Paused: {track}" if track else "Lerico — Paused"
        elif track:
            raw = f"Lerico — {track}"
        else:
            raw = "Lerico"
    return escape_markup(raw) if escape else raw


def _resolve_next_start(state: Dict[str, Any], line_index: int) -> Optional[float]:
    lines = state.get("lines")
    if not isinstance(lines, list):
        return None
    next_idx = line_index + 1
    if 0 <= next_idx < len(lines) and isinstance(lines[next_idx], dict):
        val = lines[next_idx].get("start")
        if isinstance(val, (int, float)) and math.isfinite(val):
            return float(val)
    return None


def _status_class(status: str, lyrics_status: str, daemon_available: bool, hidden: bool) -> List[str]:
    classes = ["lerico"]
    if hidden:
        classes.append("hidden")
    if not daemon_available:
        classes.append("disconnected")
        return classes

    if status == "NoPlayer":
        classes.append("no-player")
        return classes
    if status == "Stopped":
        classes.append("stopped")
        return classes
    if status == "Paused":
        classes.append("paused")
    elif status == "Playing":
        classes.append("playing")

    if lyrics_status == "loading":
        classes.append("loading")
    elif lyrics_status == "instrumental":
        classes.append("instrumental")
    elif lyrics_status == "not_found":
        classes.append("not-found")
    elif lyrics_status == "error":
        classes.append("error")
    elif lyrics_status == "none":
        classes.append("none")
    return classes


def _compute_display_state(
    state: Optional[Dict[str, Any]],
    now_monotonic: float,
    *,
    daemon_available: bool,
    max_chars: int,
    overflow_mode: str,
    plain: bool,
    hide_when_paused: bool,
    accent_tint: bool,
    icon: str,
    sung_color: str,
    unsung_color: str,
) -> Dict[str, Any]:
    safe_state = state if isinstance(state, dict) else {}
    status = str(safe_state.get("status") or "NoPlayer")
    lyrics_status = str(safe_state.get("lyrics_status") or "none")

    tooltip = _build_tooltip(
        safe_state,
        daemon_available=daemon_available,
        status=status,
        lyrics_status=lyrics_status,
        escape=True,
    )

    hidden = (
        not daemon_available
        or status in ("NoPlayer", "Stopped")
        or (status == "Paused" and hide_when_paused)
        or lyrics_status != "found"
    )
    if hidden:
        return {
            "text": "",
            "tooltip": tooltip,
            "class": _status_class(status, lyrics_status, daemon_available, True),
            "percentage": 0,
            "active": False,
            "window_offset": 0,
            "sung": 0.0,
            "text_len": 0,
            "line_index": -1,
        }

    accent_color = str(safe_state.get("accent_color") or "")
    colors = focus_colors(accent_color, accent_tint, sung_color, unsung_color)
    icon_part = escape_markup(icon) if plain else _accent_icon_markup(icon, colors, accent_tint)

    line_index_raw = safe_state.get("line_index", -1)
    line_index = int(line_index_raw) if isinstance(line_index_raw, (int, float)) else -1
    line = safe_state.get("line")
    raw_text = str(line.get("text") or "") if isinstance(line, dict) else ""

    if line_index < 0 or not isinstance(line, dict) or not raw_text:
        return {
            "text": icon_part,
            "tooltip": tooltip,
            "class": _status_class(status, lyrics_status, daemon_available, False),
            "percentage": 0,
            "active": False,
            "window_offset": 0,
            "sung": 0.0,
            "text_len": 0,
            "line_index": line_index,
        }

    pos = effective_position(safe_state, now_monotonic)
    next_start = _resolve_next_start(safe_state, line_index)
    sung = sung_chars_dict(line, pos, next_start)
    progress = line_progress_dict(line, pos, next_start)
    percentage = int(round(clamp(progress, 0.0, 1.0) * 100.0))

    mode = overflow_mode if overflow_mode in ("marquee", "truncate") else "marquee"
    if mode == "truncate":
        visible, offset = truncate_text(raw_text, max_chars)
    else:
        visible, offset = slice_marquee_text(raw_text, max_chars, progress)

    shifted_sung = clamp(sung - offset, 0.0, float(len(visible)))
    if plain:
        lyric_part = escape_markup(visible)
    else:
        lyric_part = build_pango_markup(visible, shifted_sung, colors["sung"], colors["unsung"])

    text = f"{icon_part} {lyric_part}" if icon_part else lyric_part
    return {
        "text": text,
        "tooltip": tooltip,
        "class": _status_class(status, lyrics_status, daemon_available, False),
        "percentage": percentage,
        "active": status == "Playing",
        "window_offset": offset,
        "sung": sung,
        "text_len": len(raw_text),
        "line_index": line_index,
    }


def format_waybar_payload(
    state: Optional[Dict[str, Any]],
    now_monotonic: float,
    *,
    daemon_available: bool = True,
    max_chars: int = DEFAULT_MAX_CHARS,
    overflow_mode: str = "marquee",
    plain: bool = False,
    hide_when_paused: bool = True,
    accent_tint: bool = True,
    icon: str = DEFAULT_ICON,
    sung_color: str = DEFAULT_SUNG_COLOR,
    unsung_color: str = DEFAULT_UNSUNG_COLOR,
) -> Dict[str, Any]:
    """Format daemon state into a Waybar custom-module JSON payload dict."""
    result = _compute_display_state(
        state,
        now_monotonic,
        daemon_available=daemon_available,
        max_chars=max_chars,
        overflow_mode=overflow_mode,
        plain=plain,
        hide_when_paused=hide_when_paused,
        accent_tint=accent_tint,
        icon=icon,
        sung_color=sung_color,
        unsung_color=unsung_color,
    )
    return {
        "text": result["text"],
        "tooltip": result["tooltip"],
        "class": result["class"],
        "percentage": result["percentage"],
    }


def _emit_json(payload: Dict[str, Any]) -> bool:
    """Write a single JSON line to stdout; return False on BrokenPipeError."""
    try:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return True
    except BrokenPipeError:
        return False


def _dedup_key(info: Dict[str, Any], plain: bool) -> Tuple[Any, ...]:
    cls_tuple = tuple(info["class"])
    if plain or not info["active"]:
        return (
            info["text"],
            info["tooltip"],
            cls_tuple,
            info["percentage"],
        )
    sung = info["sung"]
    text_len = info["text_len"]
    quant = int(round(sung * 2.0))
    at_start = sung <= 0.0
    at_end = text_len > 0 and sung >= float(text_len)
    return (
        info["line_index"],
        info["window_offset"],
        quant,
        at_start,
        at_end,
        info["tooltip"],
        cls_tuple,
        info["percentage"],
    )


def _fetch_daemon_state(bus: Any) -> Tuple[Optional[Dict[str, Any]], bool]:
    import dbus
    from .ipc import BUS_NAME, INTERFACE_NAME, OBJECT_PATH

    try:
        obj = bus.get_object(BUS_NAME, OBJECT_PATH, introspect=False)
        iface = dbus.Interface(obj, INTERFACE_NAME)
        raw = iface.GetState()
        parsed = json.loads(str(raw))
        if isinstance(parsed, dict):
            return parsed, True
        return None, False
    except (dbus.exceptions.DBusException, ValueError, TypeError, json.JSONDecodeError):
        return None, False


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lerico-waybar",
        description="Stream synced Lerico lyrics as Waybar custom-module JSON.",
    )
    parser.add_argument("--once", action="store_true", help="Print a single JSON payload and exit.")
    parser.add_argument("--plain", action="store_true", help="Emit plain escaped text without Pango spans.")

    pause_group = parser.add_mutually_exclusive_group()
    pause_group.add_argument(
        "--hide-when-paused",
        dest="hide_when_paused",
        action="store_true",
        default=True,
        help="Hide output when playback is paused (default).",
    )
    pause_group.add_argument(
        "--show-when-paused",
        dest="hide_when_paused",
        action="store_false",
        help="Keep displaying the paused lyric line.",
    )

    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help=f"Maximum visible characters before overflow handling (default: {DEFAULT_MAX_CHARS}).",
    )
    parser.add_argument(
        "--overflow-mode",
        choices=("marquee", "truncate"),
        default="marquee",
        help="Overflow behavior when text exceeds --max-chars (default: marquee).",
    )

    tint_group = parser.add_mutually_exclusive_group()
    tint_group.add_argument(
        "--accent-tint",
        dest="accent_tint",
        action="store_true",
        default=True,
        help="Tint icon and stock karaoke highlight with album accent color (default).",
    )
    tint_group.add_argument(
        "--no-accent-tint",
        dest="accent_tint",
        action="store_false",
        help="Disable album accent tinting.",
    )

    parser.add_argument("--icon", default=DEFAULT_ICON, help=f"Leading icon glyph (default: {DEFAULT_ICON}).")
    parser.add_argument(
        "--tick-ms",
        type=int,
        default=DEFAULT_TICK_MS,
        help=f"Local interpolation interval in ms while playing; 0 disables timer (default: {DEFAULT_TICK_MS}).",
    )
    parser.add_argument("--sung-color", default=DEFAULT_SUNG_COLOR, help="Sung text color.")
    parser.add_argument("--unsung-color", default=DEFAULT_UNSUNG_COLOR, help="Unsung text color.")
    return parser.parse_args(argv)


def _run_stream(args: argparse.Namespace) -> int:
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    from .ipc import BUS_NAME, INTERFACE_NAME, OBJECT_PATH

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()

    if args.once:
        state, available = _fetch_daemon_state(bus)
        payload = format_waybar_payload(
            state,
            time.monotonic(),
            daemon_available=available,
            max_chars=max(0, args.max_chars),
            overflow_mode=args.overflow_mode,
            plain=args.plain,
            hide_when_paused=args.hide_when_paused,
            accent_tint=args.accent_tint,
            icon=args.icon,
            sung_color=args.sung_color,
            unsung_color=args.unsung_color,
        )
        _emit_json(payload)
        return 0

    loop = GLib.MainLoop()
    current_state: Optional[Dict[str, Any]] = None
    daemon_available = False
    last_key: Optional[Tuple[Any, ...]] = None
    tick_id = 0
    quitting = False

    def stop_tick() -> None:
        nonlocal tick_id
        if tick_id > 0:
            GLib.source_remove(tick_id)
            tick_id = 0

    def quit_loop() -> None:
        nonlocal quitting
        if quitting:
            return
        quitting = True
        stop_tick()
        if loop.is_running():
            loop.quit()

    def render_and_emit() -> bool:
        nonlocal last_key
        info = _compute_display_state(
            current_state,
            time.monotonic(),
            daemon_available=daemon_available,
            max_chars=max(0, args.max_chars),
            overflow_mode=args.overflow_mode,
            plain=args.plain,
            hide_when_paused=args.hide_when_paused,
            accent_tint=args.accent_tint,
            icon=args.icon,
            sung_color=args.sung_color,
            unsung_color=args.unsung_color,
        )
        key = _dedup_key(info, args.plain)
        if key != last_key:
            payload = {
                "text": info["text"],
                "tooltip": info["tooltip"],
                "class": info["class"],
                "percentage": info["percentage"],
            }
            if not _emit_json(payload):
                quit_loop()
                return False
            last_key = key
        return bool(info["active"])

    def on_tick() -> bool:
        nonlocal tick_id
        if quitting:
            tick_id = 0
            return False
        should_continue = render_and_emit()
        if not should_continue:
            tick_id = 0
            return False
        return True

    def sync_tick(active: bool) -> None:
        nonlocal tick_id
        if active and args.tick_ms > 0 and not quitting:
            if tick_id == 0:
                tick_id = GLib.timeout_add(max(16, int(args.tick_ms)), on_tick)
        else:
            stop_tick()

    def on_state_changed(state_json: Any) -> None:
        nonlocal current_state, daemon_available
        try:
            parsed = json.loads(str(state_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            return
        if not isinstance(parsed, dict):
            return
        current_state = parsed
        daemon_available = True
        active = render_and_emit()
        sync_tick(active)

    def on_name_owner_changed(name: Any, _old_owner: Any, new_owner: Any) -> None:
        nonlocal current_state, daemon_available
        if str(name) != BUS_NAME:
            return
        if str(new_owner):
            state, available = _fetch_daemon_state(bus)
            current_state = state
            daemon_available = available
        else:
            current_state = None
            daemon_available = False
        active = render_and_emit()
        sync_tick(active)

    state_match = bus.add_signal_receiver(
        on_state_changed,
        signal_name="StateChanged",
        dbus_interface=INTERFACE_NAME,
        bus_name=BUS_NAME,
        path=OBJECT_PATH,
    )
    owner_match = bus.add_signal_receiver(
        on_name_owner_changed,
        signal_name="NameOwnerChanged",
        dbus_interface="org.freedesktop.DBus",
        bus_name="org.freedesktop.DBus",
        path="/org/freedesktop/DBus",
        arg0=BUS_NAME,
    )

    def handle_unix_signal(*_args: Any) -> bool:
        quit_loop()
        return False

    installed_glib_sigs = False
    try:
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, handle_unix_signal)
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, handle_unix_signal)
        installed_glib_sigs = True
    except (AttributeError, TypeError):
        pass

    if not installed_glib_sigs:
        signal.signal(signal.SIGINT, lambda _s, _f: GLib.idle_add(handle_unix_signal))
        signal.signal(signal.SIGTERM, lambda _s, _f: GLib.idle_add(handle_unix_signal))

    current_state, daemon_available = _fetch_daemon_state(bus)
    active = render_and_emit()
    sync_tick(active)

    try:
        if not quitting:
            loop.run()
    finally:
        stop_tick()
        for match in (state_match, owner_match):
            try:
                match.remove()
            except Exception:
                pass
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    try:
        return _run_stream(args)
    except (BrokenPipeError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
