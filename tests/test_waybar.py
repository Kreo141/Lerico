from __future__ import annotations

import json
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

from taskbar_lyrics.waybar import (
    _dedup_key,
    format_waybar_payload,
    slice_marquee_text,
    truncate_text,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _playing_state(
    text: str = "Hello world from Lerico",
    *,
    start: float = 10.0,
    end: float = 14.0,
    pos: float = 12.0,
    anchor_monotonic: float = 100.0,
    status: str = "Playing",
    lyrics_status: str = "found",
    line_index: int = 0,
    accent_color: str = "#336699",
    title: str = "Test Song",
    artist: str = "Test Artist",
    lines=None,
    words=None,
):
    line = None
    if lyrics_status == "found" and line_index >= 0:
        line = {
            "text": text,
            "start": start,
            "end": end,
            "words": words if words is not None else [],
        }
    return {
        "version": 1,
        "seq": 1,
        "status": status,
        "player": "spotify",
        "track": {
            "artist": artist,
            "title": title,
            "album": "Test Album",
            "length": 180.0,
            "art_path": "",
            "accent_color": accent_color,
        },
        "art_path": "",
        "accent_color": accent_color,
        "lyrics_status": lyrics_status,
        "provider": "lrclib",
        "word_synced": bool(words),
        "line_index": line_index,
        "line_count": len(lines) if lines is not None else (1 if line else 0),
        "line": line,
        "lines": lines if lines is not None else ([dict(line, index=0)] if line else []),
        "next_line": None,
        "position": pos,
        "anchor_monotonic": anchor_monotonic,
        "rate": 1.0,
        "progress": 0.5,
        "offset": 0.0,
    }


def _strip_tags(markup: str) -> str:
    root = ET.fromstring(f"<root>{markup}</root>")
    return "".join(root.itertext())


class TestMarqueeAndTruncate(unittest.TestCase):
    def test_short_and_exact_strings_unmodified(self) -> None:
        self.assertEqual(slice_marquee_text("hello", 10, 0.5), ("hello", 0))
        self.assertEqual(slice_marquee_text("hello", 5, 1.0), ("hello", 0))
        self.assertEqual(slice_marquee_text("hello", 0, 0.5), ("hello", 0))

    def test_marquee_window_progression_and_clamping(self) -> None:
        text = "0123456789abcdefghij"  # len 20
        self.assertEqual(slice_marquee_text(text, 10, -0.5), ("0123456789", 0))
        self.assertEqual(slice_marquee_text(text, 10, 0.0), ("0123456789", 0))
        mid, offset = slice_marquee_text(text, 10, 0.5)
        self.assertEqual(offset, 5)
        self.assertEqual(mid, text[offset : offset + 10])
        self.assertEqual(slice_marquee_text(text, 10, 1.0), ("abcdefghij", 10))
        self.assertEqual(slice_marquee_text(text, 10, 1.8), ("abcdefghij", 10))

    def test_marquee_unicode_code_points(self) -> None:
        text = "🎵日本語の歌詞テスト✨"
        sliced, offset = slice_marquee_text(text, 5, 1.0)
        self.assertEqual(len(sliced), 5)
        self.assertEqual(sliced, text[offset : offset + 5])
        self.assertEqual(sliced, "詞テスト✨")

    def test_truncate_modes(self) -> None:
        self.assertEqual(truncate_text("hello", 10), ("hello", 0))
        self.assertEqual(truncate_text("hello", 5), ("hello", 0))
        self.assertEqual(truncate_text("abcdefgh", 5), ("abcd…", 0))
        self.assertEqual(truncate_text("abcdefgh", 1), ("…", 0))
        self.assertEqual(truncate_text("abcdefgh", 0), ("abcdefgh", 0))


class TestWaybarPayload(unittest.TestCase):
    def test_disconnected_and_hidden_statuses(self) -> None:
        disc = format_waybar_payload(None, 100.0, daemon_available=False)
        self.assertEqual(disc["text"], "")
        self.assertEqual(disc["percentage"], 0)
        self.assertIn("disconnected", disc["class"])
        self.assertIn("hidden", disc["class"])

        cases = [
            (_playing_state(status="NoPlayer", lyrics_status="none"), "no-player"),
            (_playing_state(status="Stopped", lyrics_status="found"), "stopped"),
            (_playing_state(status="Paused", lyrics_status="found"), "paused"),
            (_playing_state(status="Playing", lyrics_status="loading"), "loading"),
            (_playing_state(status="Playing", lyrics_status="instrumental"), "instrumental"),
            (_playing_state(status="Playing", lyrics_status="not_found"), "not-found"),
            (_playing_state(status="Playing", lyrics_status="error"), "error"),
            (_playing_state(status="Playing", lyrics_status="none"), "none"),
        ]
        for state, expected_class in cases:
            with self.subTest(expected_class=expected_class):
                payload = format_waybar_payload(state, 100.0, hide_when_paused=True)
                self.assertEqual(set(payload.keys()), {"text", "tooltip", "class", "percentage"})
                self.assertEqual(payload["text"], "")
                self.assertEqual(payload["percentage"], 0)
                self.assertIn("lerico", payload["class"])
                self.assertIn("hidden", payload["class"])
                self.assertIn(expected_class, payload["class"])
                # Tooltip must remain valid XML/Pango.
                ET.fromstring(f"<root>{payload['tooltip']}</root>")

    def test_show_when_paused(self) -> None:
        state = _playing_state("Paused line", start=10.0, end=14.0, pos=12.0, status="Paused")
        # Even if now_monotonic advances, paused position stays anchored at 12.0.
        payload = format_waybar_payload(state, 200.0, hide_when_paused=False)
        self.assertEqual(payload["class"], ["lerico", "paused"])
        self.assertNotIn("hidden", payload["class"])
        self.assertEqual(payload["percentage"], 50)
        self.assertEqual(_strip_tags(payload["text"]), "♪ Paused line")

    def test_before_first_line_and_empty_line_show_icon(self) -> None:
        st_before = _playing_state(line_index=-1)
        p1 = format_waybar_payload(st_before, 100.0)
        self.assertEqual(p1["class"], ["lerico", "playing"])
        self.assertEqual(p1["percentage"], 0)
        self.assertEqual(_strip_tags(p1["text"]), "♪")

        st_empty = _playing_state(text="", line_index=0)
        p2 = format_waybar_payload(st_empty, 100.0)
        self.assertEqual(p2["percentage"], 0)
        self.assertEqual(_strip_tags(p2["text"]), "♪")

    def test_playing_interpolation_and_pango_validity(self) -> None:
        state = _playing_state("0123456789", start=10.0, end=20.0, pos=10.0, anchor_monotonic=100.0)
        p = format_waybar_payload(state, 102.5, accent_tint=True)
        self.assertEqual(p["percentage"], 25)
        self.assertEqual(p["class"], ["lerico", "playing"])
        self.assertIn("<span ", p["text"])
        self.assertEqual(_strip_tags(p["text"]), "♪ 0123456789")

        # Next line start in `lines` is used when current line has no explicit end.
        lines = [
            {"index": 0, "start": 10.0, "end": None, "text": "abcd", "words": []},
            {"index": 1, "start": 14.0, "end": 18.0, "text": "efgh", "words": []},
        ]
        st_no_end = _playing_state("abcd", start=10.0, end=None, pos=13.0, anchor_monotonic=100.0, lines=lines)
        p_no_end = format_waybar_payload(st_no_end, 100.0)
        self.assertEqual(p_no_end["percentage"], 75)

    def test_marquee_shifts_sung_offset_in_markup(self) -> None:
        text = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"  # 26 chars
        # At 50% (pos=15 in [10,20]): sung=13, max_chars=10, offset=round(16*0.5)=8
        # Visible window: text[8:18] == "IJKLMNOPQR", shifted_sung = 13 - 8 = 5 ("IJKLM" sung)
        state = _playing_state(text, start=10.0, end=20.0, pos=15.0, anchor_monotonic=100.0)
        p = format_waybar_payload(
            state,
            100.0,
            max_chars=10,
            overflow_mode="marquee",
            accent_tint=False,
            sung_color="#00ff00",
            unsung_color="#ff0000",
        )
        self.assertEqual(_strip_tags(p["text"]), "♪ IJKLMNOPQR")
        self.assertIn('foreground="#00ff00" fgalpha="65535">IJKLM</span>', p["text"])
        self.assertIn('foreground="#ff0000" fgalpha="65535">NOPQR</span>', p["text"])

    def test_truncate_overflow_and_plain_mode(self) -> None:
        text = "One two three four five"
        state = _playing_state(text, start=0.0, end=10.0, pos=5.0, anchor_monotonic=50.0)
        p_trunc = format_waybar_payload(state, 50.0, max_chars=10, overflow_mode="truncate")
        self.assertEqual(_strip_tags(p_trunc["text"]), "♪ One two t…")

        p_plain = format_waybar_payload(
            _playing_state("Rock & <Roll> '99 \"Live\"", title="A & B", artist="<C>"),
            100.0,
            plain=True,
        )
        self.assertNotIn("<span", p_plain["text"])
        self.assertIn("Rock &amp; &lt;Roll&gt; &apos;99 &quot;Live&quot;", p_plain["text"])
        self.assertIn("A &amp; B", p_plain["tooltip"])
        self.assertIn("&lt;C&gt;", p_plain["tooltip"])
        self.assertEqual(_strip_tags(p_plain["text"]), "♪ Rock & <Roll> '99 \"Live\"")

    def test_accent_tint_toggle(self) -> None:
        state = _playing_state("Hello", start=0.0, end=4.0, pos=2.0, anchor_monotonic=10.0, accent_color="#336699")
        tinted = format_waybar_payload(state, 10.0, accent_tint=True)
        untinted = format_waybar_payload(state, 10.0, accent_tint=False)
        # Tinted spans the icon and shifts stock white sung color to a tinted hex.
        self.assertTrue(tinted["text"].startswith('<span foreground="#'))
        self.assertTrue(untinted["text"].startswith("♪ "))
        self.assertIn('foreground="#ffffff"', untinted["text"])
        self.assertNotIn('foreground="#ffffff"', tinted["text"])

    def test_dedup_key_behavior(self) -> None:
        base = {
            "text": "a",
            "tooltip": "t",
            "class": ["lerico", "playing"],
            "percentage": 50,
            "active": True,
            "window_offset": 0,
            "sung": 5.01,
            "text_len": 10,
            "line_index": 0,
        }
        same_quant = dict(base, text="b", sung=5.12)
        next_quant = dict(base, text="c", sung=5.55)
        self.assertEqual(_dedup_key(base, plain=False), _dedup_key(same_quant, plain=False))
        self.assertNotEqual(_dedup_key(base, plain=False), _dedup_key(next_quant, plain=False))
        self.assertNotEqual(_dedup_key(base, plain=True), _dedup_key(same_quant, plain=True))

    def test_waybar_config_jsonc_valid(self) -> None:
        cfg_path = REPO_ROOT / "frontends" / "waybar" / "config.jsonc"
        raw = cfg_path.read_text(encoding="utf-8")
        # Strip // line comments (none appear inside string values in this config).
        stripped = re.sub(r"(?m)^\s*//.*$", "", raw)
        data = json.loads(stripped)
        self.assertIn("custom/lerico", data)
        mod = data["custom/lerico"]
        self.assertEqual(mod["exec"], "lerico-waybar")
        self.assertEqual(mod["return-type"], "json")
        self.assertFalse(mod["escape"])
        self.assertEqual(mod["on-click"], "lerico-focus")
        self.assertIn("org.taskbarlyrics.Daemon1.Refetch", mod["on-click-right"])


if __name__ == "__main__":
    unittest.main()
