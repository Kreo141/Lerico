from __future__ import annotations

import math
import os
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from taskbar_lyrics.focus_window import (
    build_focus_css,
    build_track_key,
    compute_drag_seek_ms,
    should_accept_drag_seek,
)
from taskbar_lyrics.xfce import format_genmon_output

REPO_ROOT = Path(__file__).resolve().parent.parent


def _state(
    text: str = "Sync line here",
    *,
    start: float = 10.0,
    end: float = 14.0,
    pos: float = 12.0,
    anchor_monotonic: float = 100.0,
    status: str = "Playing",
    lyrics_status: str = "found",
    line_index: int = 0,
    title: str = "Song",
    artist: str = "Artist",
    accent_color: str = "#336699",
    length: float = 200.0,
    player: str = "spotify",
):
    line = None
    if lyrics_status == "found" and line_index >= 0:
        line = {"text": text, "start": start, "end": end, "words": []}
    return {
        "version": 1,
        "seq": 1,
        "status": status,
        "player": player,
        "track": {
            "artist": artist,
            "title": title,
            "album": "Album",
            "length": length,
            "art_path": "",
            "accent_color": accent_color,
        },
        "art_path": "",
        "accent_color": accent_color,
        "lyrics_status": lyrics_status,
        "provider": "lrclib",
        "word_synced": False,
        "line_index": line_index,
        "line_count": 1 if line else 0,
        "line": line,
        "lines": [dict(line, index=0)] if line else [],
        "next_line": None,
        "position": pos,
        "anchor_monotonic": anchor_monotonic,
        "rate": 1.0,
        "progress": 0.5,
        "offset": 0.0,
    }


def _parse_genmon(xml_text: str) -> ET.Element:
    return ET.fromstring(f"<genmon>{xml_text}</genmon>")


class TestXfceGenmon(unittest.TestCase):
    def test_hidden_and_disconnected_emit_empty_txt_without_click(self) -> None:
        disc = format_genmon_output(None, 100.0, daemon_available=False)
        root = _parse_genmon(disc)
        self.assertEqual(root.findtext("txt"), "")
        self.assertIn("Daemon not running", root.findtext("tool") or "")
        self.assertIsNone(root.find("txtclick"))

        for st in (
            _state(status="NoPlayer", lyrics_status="none"),
            _state(status="Stopped", lyrics_status="found"),
            _state(status="Paused", lyrics_status="found"),
            _state(status="Playing", lyrics_status="loading"),
            _state(status="Playing", lyrics_status="instrumental"),
            _state(status="Playing", lyrics_status="not_found"),
            _state(status="Playing", lyrics_status="error"),
            _state(status="Playing", lyrics_status="none"),
        ):
            out = format_genmon_output(st, 100.0, hide_when_paused=True)
            parsed = _parse_genmon(out)
            self.assertEqual(parsed.findtext("txt"), "")
            self.assertTrue((parsed.findtext("tool") or "").startswith("Lerico"))
            self.assertIsNone(parsed.find("txtclick"))

    def test_playing_line_emits_valid_xml_tags(self) -> None:
        out = format_genmon_output(
            _state("Hello & <World>", title="Rock & Roll", artist="A < B"),
            100.0,
            click_cmd="lerico-focus --show",
        )
        parsed = _parse_genmon(out)
        txt_el = parsed.find("txt")
        self.assertIsNotNone(txt_el)
        self.assertEqual("".join(txt_el.itertext()), "♪ Hello & <World>")
        self.assertEqual(parsed.findtext("tool"), "Lerico — Rock & Roll — A < B")
        self.assertEqual(parsed.findtext("txtclick"), "lerico-focus --show")

    def test_plain_truncate_paused_and_click_escaping(self) -> None:
        st = _state("0123456789ABCDEF", status="Paused", pos=12.0)
        out = format_genmon_output(
            st,
            200.0,
            hide_when_paused=False,
            max_chars=10,
            overflow_mode="truncate",
            plain=True,
            accent_tint=False,
            click_cmd="echo 'a & b' <x>",
        )
        self.assertNotIn("<span", out)
        parsed = _parse_genmon(out)
        self.assertEqual(parsed.findtext("txt"), "♪ 012345678…")
        self.assertEqual(parsed.findtext("txtclick"), "echo 'a & b' <x>")

        no_click = format_genmon_output(_state("Hi"), 100.0, click_cmd="")
        parsed_no_click = _parse_genmon(no_click)
        self.assertIsNone(parsed_no_click.find("txtclick"))

    def test_before_first_line_shows_icon(self) -> None:
        out = format_genmon_output(_state(line_index=-1), 100.0)
        parsed = _parse_genmon(out)
        txt_el = parsed.find("txt")
        self.assertIsNotNone(txt_el)
        self.assertEqual("".join(txt_el.itertext()), "♪")

    def test_genmon_script_executable(self) -> None:
        script = REPO_ROOT / "frontends" / "xfce" / "lerico-xfce-genmon.sh"
        self.assertTrue(script.is_file())
        self.assertTrue(os.access(script, os.X_OK))


class TestFocusWindowHelpers(unittest.TestCase):
    def test_build_focus_css_tinted_and_untinted(self) -> None:
        css_tinted = build_focus_css("#d9b48d", True, "25,40,52")
        self.assertIn("25,40,52", css_tinted)
        self.assertIn("#d9b48d", css_tinted)
        self.assertIn(".lerico-focus-header", css_tinted)
        self.assertIn(".lerico-focus-pin-active", css_tinted)
        self.assertIn(".lerico-focus-row-past", css_tinted)
        self.assertIn(".lerico-focus-row-upcoming", css_tinted)
        self.assertIn(".lerico-focus-row-active", css_tinted)
        self.assertIn(".lerico-focus-follow", css_tinted)
        self.assertNotIn("-slider-", css_tinted)
        self.assertNotIn("background-gradient-direction", css_tinted)

        css_plain = build_focus_css("#d9b48d", False, "20,38,49")
        self.assertIn("20,38,49", css_plain)
        self.assertNotIn("#d9b48d", css_plain)
        self.assertIn("#885f55", css_plain)

    def test_compute_drag_seek_ms(self) -> None:
        self.assertEqual(compute_drag_seek_ms(0.0, 200.0, 0.0), 0)
        self.assertEqual(compute_drag_seek_ms(0.5, 200.0, 0.0), 100000)
        self.assertEqual(compute_drag_seek_ms(0.5, 200.0, 1.25), 101250)
        self.assertEqual(compute_drag_seek_ms(0.0, 200.0, -5.0), 0)
        self.assertEqual(compute_drag_seek_ms(1.5, 100.0, 0.0), 100000)
        self.assertEqual(compute_drag_seek_ms(-0.5, 100.0, 0.0), 0)
        self.assertEqual(compute_drag_seek_ms(0.5, 0.0, 0.0), 0)
        self.assertEqual(compute_drag_seek_ms(0.5, -10.0, 0.0), 0)
        self.assertEqual(compute_drag_seek_ms(math.nan, 100.0, math.inf), 0)

    def test_build_track_key_and_drag_acceptance(self) -> None:
        st_a = _state(player="spotify", title="A", artist="X", length=180.0004)
        st_b = _state(player="spotify", title="B", artist="X", length=180.0)
        st_vlc = _state(player="vlc", title="A", artist="X", length=180.0)

        key_a = build_track_key(st_a)
        key_b = build_track_key(st_b)
        key_vlc = build_track_key(st_vlc)
        self.assertEqual(key_a, ("spotify", "X", "A", "Album", 180.0))
        self.assertNotEqual(key_a, key_b)
        self.assertNotEqual(key_a, key_vlc)
        self.assertEqual(build_track_key(None), ("", "", "", "", 0.0))

        self.assertTrue(should_accept_drag_seek(key_a, key_a, 180.0))
        self.assertTrue(should_accept_drag_seek("track-1", "track-1", 120.0))
        self.assertFalse(should_accept_drag_seek(key_a, key_b, 180.0))
        self.assertFalse(should_accept_drag_seek(key_a, key_a, 0.0))
        self.assertFalse(should_accept_drag_seek(key_a, key_a, -1.0))
        self.assertFalse(should_accept_drag_seek(key_a, key_a, math.nan))
        self.assertFalse(should_accept_drag_seek(None, key_a, 180.0))
        self.assertFalse(should_accept_drag_seek("", "", 180.0))
        self.assertFalse(should_accept_drag_seek(("", "", "", "", 0.0), ("", "", "", "", 0.0), 180.0))


if __name__ == "__main__":
    unittest.main()
