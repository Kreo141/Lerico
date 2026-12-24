from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Dict, Optional, Sequence

from .highlight import escape_markup
from .waybar import (
    DEFAULT_ICON,
    DEFAULT_MAX_CHARS,
    DEFAULT_SUNG_COLOR,
    DEFAULT_UNSUNG_COLOR,
    _compute_display_state,
)

DEFAULT_CLICK_CMD = "lerico-focus"


def format_genmon_output(
    state: Optional[Dict[str, Any]],
    now_monotonic: float,
    *,
    daemon_available: bool = True,
    max_chars: int = DEFAULT_MAX_CHARS,
    overflow_mode: str = "marquee",
    hide_when_paused: bool = True,
    accent_tint: bool = True,
    icon: str = DEFAULT_ICON,
    click_cmd: str = DEFAULT_CLICK_CMD,
    plain: bool = False,
    sung_color: str = DEFAULT_SUNG_COLOR,
    unsung_color: str = DEFAULT_UNSUNG_COLOR,
) -> str:
    """Format daemon state as valid xfce4-genmon-plugin XML tags."""
    info = _compute_display_state(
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
    txt = info["text"]
    # info["tooltip"] is already markup-escaped by _compute_display_state.
    tool = info["tooltip"]
    if not txt:
        return f"<txt></txt>\n<tool>{tool}</tool>"

    lines = [
        f"<txt>{txt}</txt>",
        f"<tool>{tool}</tool>",
    ]
    if click_cmd:
        lines.append(f"<txtclick>{escape_markup(click_cmd)}</txtclick>")
    return "\n".join(lines)


def _fetch_state() -> tuple[Optional[Dict[str, Any]], bool]:
    try:
        import dbus
        from .waybar import _fetch_daemon_state

        bus = dbus.SessionBus()
        return _fetch_daemon_state(bus)
    except Exception:
        return None, False


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lerico-xfce-genmon",
        description="Emit xfce4-genmon-plugin XML markup for the current Lerico lyric line.",
    )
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
        "--click-cmd",
        default=DEFAULT_CLICK_CMD,
        help=f"Command executed when clicking the panel text (default: {DEFAULT_CLICK_CMD}).",
    )
    parser.add_argument("--sung-color", default=DEFAULT_SUNG_COLOR, help="Sung text color.")
    parser.add_argument("--unsung-color", default=DEFAULT_UNSUNG_COLOR, help="Unsung text color.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    state, available = _fetch_state()
    output = format_genmon_output(
        state,
        time.monotonic(),
        daemon_available=available,
        max_chars=max(0, args.max_chars),
        overflow_mode=args.overflow_mode,
        hide_when_paused=args.hide_when_paused,
        accent_tint=args.accent_tint,
        icon=args.icon,
        click_cmd=args.click_cmd,
        plain=args.plain,
        sung_color=args.sung_color,
        unsung_color=args.unsung_color,
    )
    try:
        sys.stdout.write(output + "\n")
        sys.stdout.flush()
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
