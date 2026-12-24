from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_RGB_COLOR_RE = re.compile(
    r"^rgba?\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*,"
    r"\s*([+-]?\d+(?:\.\d+)?)(?:\s*,\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)))?\s*\)$",
    re.IGNORECASE,
)


def _finite_float(val: Any, default: float) -> float:
    if isinstance(val, bool) or val is None:
        return default
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else default
    if isinstance(val, str):
        try:
            fval = float(val)
        except ValueError:
            return default
        return fval if math.isfinite(fval) else default
    return default


def _to_float_or_nan(val: Any) -> float:
    if isinstance(val, bool) or val is None:
        return math.nan
    try:
        return float(val)
    except (TypeError, ValueError):
        return math.nan


def clamp(val: float, lo: float, hi: float) -> float:
    """Clamp val to the inclusive range [lo, hi]; NaN and non-numbers fall back to lo."""
    if isinstance(val, bool) or not isinstance(val, (int, float)) or math.isnan(val):
        return lo
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def effective_position(state: dict, now_monotonic: float) -> float:
    """Extrapolate playback position from an IPC state dict at now_monotonic."""
    if not state:
        return 0.0
    raw_pos = state.get("position")
    base_pos = (
        float(raw_pos)
        if not isinstance(raw_pos, bool)
        and isinstance(raw_pos, (int, float))
        and math.isfinite(raw_pos)
        else 0.0
    )
    if state.get("status") != "Playing":
        return base_pos

    anchor = state.get("anchor_monotonic")
    if (
        isinstance(anchor, bool)
        or not isinstance(anchor, (int, float))
        or not math.isfinite(anchor)
        or isinstance(now_monotonic, bool)
        or not isinstance(now_monotonic, (int, float))
        or not math.isfinite(now_monotonic)
    ):
        return base_pos

    raw_rate = state.get("rate")
    rate = (
        float(raw_rate)
        if not isinstance(raw_rate, bool)
        and isinstance(raw_rate, (int, float))
        and math.isfinite(raw_rate)
        else 1.0
    )
    return base_pos + (float(now_monotonic) - float(anchor)) * rate


def effective_end_dict(line: dict, next_start: Optional[float] = None) -> float:
    """Compute effective end timestamp for a serialized lyric line dict."""
    if not line:
        return 0.5
    raw_start = line.get("start")
    start = (
        float(raw_start)
        if not isinstance(raw_start, bool)
        and isinstance(raw_start, (int, float))
        and math.isfinite(raw_start)
        else 0.0
    )
    raw_text = line.get("text")
    text = "" if raw_text is None else str(raw_text)
    text_len = len(text)

    raw_end = line.get("end")
    parsed_end = _finite_float(raw_end, math.nan)
    parsed_next = _finite_float(next_start, math.nan)
    if math.isfinite(parsed_end):
        end = parsed_end
    elif math.isfinite(parsed_next):
        end = parsed_next
    else:
        end = start + 5.0

    if end - start > 10.0:
        end = start + clamp(0.07 * text_len + 1.5, 2.0, 10.0)
    if end <= start:
        end = start + 0.5
    return end


def sung_chars_dict(
    line: dict, pos: float, next_start: Optional[float] = None
) -> float:
    """Compute sung character count (Unicode code points) for a line dict at pos."""
    if not line or line.get("text") is None:
        return 0.0
    text = str(line.get("text"))
    total_len = len(text)
    if total_len == 0:
        return 0.0

    p = (
        float(pos)
        if not isinstance(pos, bool)
        and isinstance(pos, (int, float))
        and math.isfinite(pos)
        else 0.0
    )
    raw_words = line.get("words")
    words = raw_words if isinstance(raw_words, (list, tuple)) else None

    if words:
        sung = 0.0
        for w in words:
            if isinstance(w, (list, tuple)):
                if len(w) < 3:
                    continue
                ws = _to_float_or_nan(w[0])
                we = _to_float_or_nan(w[1])
                wt = "" if w[2] is None else str(w[2])
            elif isinstance(w, dict):
                ws = _to_float_or_nan(w.get("start"))
                we = _to_float_or_nan(w.get("end"))
                wt = "" if w.get("text") is None else str(w.get("text"))
            else:
                continue

            wlen = len(wt)
            if wlen == 0:
                continue
            if p >= we:
                sung += wlen
            elif p > ws:
                dur = we - ws
                frac = clamp((p - ws) / dur, 0.0, 1.0) if dur > 0.0 else 1.0
                sung += wlen * frac
        return float(clamp(sung, 0.0, float(total_len)))

    raw_start = line.get("start")
    start = (
        float(raw_start)
        if not isinstance(raw_start, bool)
        and isinstance(raw_start, (int, float))
        and math.isfinite(raw_start)
        else 0.0
    )
    end = effective_end_dict(line, next_start)
    dur = end - start
    if dur > 0.0:
        frac = clamp((p - start) / dur, 0.0, 1.0)
    else:
        frac = 1.0 if p >= start else 0.0
    return float(total_len * frac)


def line_progress_dict(
    line: dict, pos: float, next_start: Optional[float] = None
) -> float:
    """Compute normalized line progress in [0.0, 1.0] for a serialized line dict."""
    if not line or line.get("text") is None:
        return 0.0
    text_len = max(1, len(str(line.get("text"))))
    return float(clamp(sung_chars_dict(line, pos, next_start) / text_len, 0.0, 1.0))


def escape_markup(text: Optional[str]) -> str:
    """Escape XML/Pango special characters."""
    if text is None:
        return ""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def _to_hex_byte(n: float) -> str:
    return f"{_round_half_up(clamp(n, 0.0, 255.0)):02x}"


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color[1:] if hex_color.startswith("#") else hex_color
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _to_fg_alpha(alpha: float) -> int:
    return int(clamp(_round_half_up(clamp(alpha, 0.0, 1.0) * 65535.0), 1, 65535))


def _span(hex_color: str, alpha: float, raw_text: str) -> str:
    return (
        f'<span foreground="{hex_color}" fgalpha="{_to_fg_alpha(alpha)}">'
        f"{escape_markup(raw_text)}</span>"
    )


def parse_color(color: Any) -> Tuple[str, float]:
    """Parse #rgb, #rrggbb, #rrggbbaa, rgb(...), or rgba(...) into (hex, alpha)."""
    fallback = ("#ffffff", 1.0)
    if not isinstance(color, str):
        return fallback

    s = color.strip()
    hex_match = _HEX_COLOR_RE.match(s)
    if hex_match:
        h = hex_match.group(1)
        if len(h) == 3:
            return (f"#{h[0]}{h[0]}{h[1]}{h[1]}{h[2]}{h[2]}".lower(), 1.0)
        if len(h) == 6:
            return (f"#{h}".lower(), 1.0)
        alpha = int(h[6:8], 16) / 255.0
        return (f"#{h[0:6]}".lower(), float(clamp(alpha, 0.0, 1.0)))

    rgb_match = _RGB_COLOR_RE.match(s)
    if rgb_match:
        r = float(rgb_match.group(1))
        g = float(rgb_match.group(2))
        b = float(rgb_match.group(3))
        a = float(rgb_match.group(4)) if rgb_match.group(4) is not None else 1.0
        return (
            f"#{_to_hex_byte(r)}{_to_hex_byte(g)}{_to_hex_byte(b)}",
            float(clamp(a, 0.0, 1.0)),
        )

    return fallback


def focus_colors(
    accent: Optional[str],
    tint: bool,
    sung: str = "rgb(255,255,255)",
    unsung: str = "rgba(255,255,255,0.45)",
) -> Dict[str, str]:
    """Compute focus overlay palette matching highlight.js focusColors."""
    background = [20, 38, 49]
    if tint and isinstance(accent, str) and _HEX6_RE.match(accent):
        rgb = _hex_to_rgb(accent)
        key = [_round_half_up(115 + c * 0.55) for c in rgb]
        base = [_round_half_up(background[i] * 0.76 + rgb[i] * 0.10) for i in range(3)]
    else:
        key = [255, 180, 141]
        base = background

    accent_hex = f"#{key[0]:02x}{key[1]:02x}{key[2]:02x}"

    def stock_white(col: Any, alpha: float) -> bool:
        parsed_hex, parsed_alpha = parse_color(col)
        return parsed_hex == "#ffffff" and abs(parsed_alpha - alpha) <= 1e-6

    return {
        "base": ",".join(str(c) for c in base),
        "accent": accent_hex if tint else "#f9f7f4",
        "sung": accent_hex if (tint and stock_white(sung, 1.0)) else sung,
        "unsung": "#f9f7f4" if (tint and stock_white(unsung, 0.45)) else unsung,
    }


def build_pango_markup(text: str, sung_float: float, sung: str, unsung: str) -> str:
    """Build 3-span Pango markup with interpolated color and fgalpha on the fractional code point."""
    raw = "" if text is None else str(text)
    if not raw:
        return ""

    sung_hex, sung_alpha = parse_color(sung)
    unsung_hex, unsung_alpha = parse_color(unsung)

    s = float(clamp(sung_float, 0.0, float(len(raw))))
    full_count = int(math.floor(s))
    frac = s - full_count

    parts: List[str] = []
    if full_count > 0:
        parts.append(_span(sung_hex, sung_alpha, raw[:full_count]))

    rest_start = full_count
    if frac > 0.0 and full_count < len(raw):
        sr, sg, sb = _hex_to_rgb(sung_hex)
        ur, ug, ub = _hex_to_rgb(unsung_hex)
        mr = ur + (sr - ur) * frac
        mg = ug + (sg - ug) * frac
        mb = ub + (sb - ub) * frac
        ma = unsung_alpha + (sung_alpha - unsung_alpha) * frac
        m_hex = f"#{_to_hex_byte(mr)}{_to_hex_byte(mg)}{_to_hex_byte(mb)}"
        parts.append(_span(m_hex, ma, raw[full_count]))
        rest_start = full_count + 1

    if rest_start < len(raw):
        parts.append(_span(unsung_hex, unsung_alpha, raw[rest_start:]))

    return "".join(parts)


def format_time(seconds: float) -> str:
    """Format non-negative seconds as M:SS."""
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
    ):
        whole = 0
    else:
        whole = int(max(0.0, seconds))
    return f"{whole // 60}:{whole % 60:02d}"
