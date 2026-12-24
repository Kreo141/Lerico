import unittest

from taskbar_lyrics import highlight as H
from taskbar_lyrics.models import Line, Word
from taskbar_lyrics.sync import effective_end, line_progress, sung_chars


class TestHighlightPy(unittest.TestCase):
    def test_clamp(self) -> None:
        self.assertEqual(H.clamp(-5, 0, 10), 0)
        self.assertEqual(H.clamp(15, 0, 10), 10)
        self.assertEqual(H.clamp(4.5, 0, 10), 4.5)
        self.assertEqual(H.clamp(float("nan"), 0.0, 10.0), 0.0)
        self.assertEqual(H.clamp(True, 0.0, 10.0), 0.0)  # type: ignore[arg-type]

    def test_effective_position(self) -> None:
        self.assertEqual(H.effective_position({}, 100.0), 0.0)
        self.assertAlmostEqual(
            H.effective_position(
                {"status": "Playing", "position": 10.0, "anchor_monotonic": 100.0, "rate": 1.0},
                102.5,
            ),
            12.5,
        )
        self.assertAlmostEqual(
            H.effective_position(
                {"status": "Playing", "position": 10.0, "anchor_monotonic": 100.0, "rate": 1.5},
                102.0,
            ),
            13.0,
        )
        self.assertAlmostEqual(
            H.effective_position(
                {"status": "Paused", "position": 10.0, "anchor_monotonic": 100.0, "rate": 1.0},
                150.0,
            ),
            10.0,
        )
        self.assertAlmostEqual(
            H.effective_position(
                {"status": "Playing", "position": 10.0, "anchor_monotonic": None, "rate": 1.0},
                105.0,
            ),
            10.0,
        )
        # Missing rate defaults to 1.0
        self.assertAlmostEqual(
            H.effective_position(
                {"status": "Playing", "position": 5.0, "anchor_monotonic": 10.0},
                13.0,
            ),
            8.0,
        )

    def test_effective_end_dict_and_sync_parity(self) -> None:
        self.assertAlmostEqual(H.effective_end_dict({}), 0.5)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "end": 13.5, "text": "Hi"}, 20.0), 13.5)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "text": "Short"}, 13.0), 13.0)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "text": "No next"}, None), 15.0)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "text": "0123456789"}, 50.0), 12.2)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "text": ""}, 50.0), 12.0)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "text": "a" * 200}, 50.0), 20.0)
        self.assertAlmostEqual(H.effective_end_dict({"start": 10.0, "end": 10.0, "text": "Zero"}), 10.5)

        ln = Line(start=10.0, text="0123456789", end=None)
        self.assertAlmostEqual(
            H.effective_end_dict({"start": ln.start, "end": ln.end, "text": ln.text}, 50.0),
            effective_end(ln, 50.0),
        )

    def test_sung_chars_and_progress(self) -> None:
        line_only = {"start": 10.0, "end": 14.0, "text": "Hello 😊!"}
        self.assertEqual(len(line_only["text"]), 8)
        self.assertAlmostEqual(H.sung_chars_dict(line_only, 9.0), 0.0)
        self.assertAlmostEqual(H.sung_chars_dict(line_only, 12.0), 4.0)
        self.assertAlmostEqual(H.sung_chars_dict(line_only, 15.0), 8.0)
        self.assertAlmostEqual(H.line_progress_dict(line_only, 12.0), 0.5)

        self.assertEqual(H.sung_chars_dict({"start": 5.0, "end": 8.0, "text": ""}, 6.0), 0.0)
        self.assertEqual(H.line_progress_dict({"start": 5.0, "end": 8.0, "text": ""}, 6.0), 0.0)

        word_line = {
            "start": 10.0,
            "end": 13.0,
            "text": "We are one",
            "words": [
                [10.0, 11.0, "We "],
                [11.0, 12.0, "are "],
                [12.0, 13.0, "one"],
            ],
        }
        self.assertAlmostEqual(H.sung_chars_dict(word_line, 9.5), 0.0)
        self.assertAlmostEqual(H.sung_chars_dict(word_line, 10.5), 1.5)
        self.assertAlmostEqual(H.sung_chars_dict(word_line, 11.5), 5.0)
        self.assertAlmostEqual(H.sung_chars_dict(word_line, 13.5), 10.0)
        self.assertAlmostEqual(H.line_progress_dict(word_line, 11.5), 0.5)

        # Dict word entries
        word_dict_line = {
            "start": 10.0,
            "end": 12.0,
            "text": "Hi 😊",
            "words": [
                {"start": 10.0, "end": 11.0, "text": "Hi "},
                {"start": 11.0, "end": 12.0, "text": "😊"},
            ],
        }
        self.assertAlmostEqual(H.sung_chars_dict(word_dict_line, 11.5), 3.5)

        # Parity with sync.py
        model_line = Line(
            start=10.0,
            text="We are one",
            end=13.0,
            words=[
                Word(start=10.0, end=11.0, text="We "),
                Word(start=11.0, end=12.0, text="are "),
                Word(start=12.0, end=13.0, text="one"),
            ],
        )
        for pos in (9.5, 10.5, 11.0, 11.5, 12.25, 13.5):
            self.assertAlmostEqual(H.sung_chars_dict(word_line, pos), sung_chars(model_line, pos))
            self.assertAlmostEqual(
                H.line_progress_dict(word_line, pos), line_progress(model_line, pos)
            )

    def test_escape_markup(self) -> None:
        self.assertEqual(H.escape_markup(None), "")
        self.assertEqual(H.escape_markup('&<>"\''), "&amp;&lt;&gt;&quot;&apos;")

    def test_parse_color(self) -> None:
        self.assertEqual(H.parse_color("#abc"), ("#aabbcc", 1.0))
        self.assertEqual(H.parse_color("#1a2B3c"), ("#1a2b3c", 1.0))
        hx, alpha = H.parse_color("#11223380")
        self.assertEqual(hx, "#112233")
        self.assertAlmostEqual(alpha, 128 / 255.0, places=6)
        self.assertEqual(H.parse_color("rgb(255, 128, 0)"), ("#ff8000", 1.0))
        hx2, alpha2 = H.parse_color("rgba(255,255,255,0.45)")
        self.assertEqual(hx2, "#ffffff")
        self.assertAlmostEqual(alpha2, 0.45, places=6)
        hx3, alpha3 = H.parse_color("rgba(0, 0, 0, .5)")
        self.assertEqual(hx3, "#000000")
        self.assertAlmostEqual(alpha3, 0.5, places=6)
        self.assertEqual(H.parse_color("not-a-color"), ("#ffffff", 1.0))
        self.assertEqual(H.parse_color(None), ("#ffffff", 1.0))
        self.assertEqual(H.parse_color("rgba(255,255,255,)"), ("#ffffff", 1.0))

    def test_focus_colors(self) -> None:
        focus = H.focus_colors("#db6b45", True)
        self.assertEqual(focus["base"], "37,40,44")
        self.assertEqual(focus["accent"], "#ebae99")
        self.assertEqual(focus["sung"], "#ebae99")
        self.assertEqual(focus["unsung"], "#f9f7f4")

        custom = H.focus_colors("#db6b45", True, "#00ffaa", "#abcdef")
        self.assertEqual(custom["sung"], "#00ffaa")
        self.assertEqual(custom["unsung"], "#abcdef")

        off = H.focus_colors("#db6b45", False)
        self.assertEqual(off["accent"], "#f9f7f4")
        self.assertEqual(off["sung"], "rgb(255,255,255)")
        self.assertEqual(off["unsung"], "rgba(255,255,255,0.45)")

        fallback = H.focus_colors("invalid", True)
        self.assertEqual(fallback["base"], "20,38,49")
        self.assertEqual(fallback["accent"], "#ffb48d")
        self.assertEqual(fallback["sung"], "#ffb48d")
        self.assertEqual(fallback["unsung"], "#f9f7f4")

        # JS Math.round half-up parity: 115 + 10 * 0.55 = 120.5 -> 121 (0x79), not banker's 120 (0x78)
        half_up = H.focus_colors("#00000a", True)
        self.assertEqual(half_up["accent"], "#737379")
        self.assertEqual(half_up["sung"], "#737379")

    def test_build_pango_markup(self) -> None:
        self.assertEqual(H.build_pango_markup("", 2.0, "#fff", "#000"), "")

        m_frac = H.build_pango_markup("abc", 1.5, "rgb(255,0,0)", "rgba(0,0,255,0.5)")
        self.assertEqual(m_frac.count("<span "), 3)
        self.assertIn('foreground="#ff0000" fgalpha="65535">a</span>', m_frac)
        self.assertIn('foreground="#800080" fgalpha="49151">b</span>', m_frac)
        self.assertIn('foreground="#0000ff" fgalpha="32768">c</span>', m_frac)

        m_zero = H.build_pango_markup("hi", 0.0, "rgb(255,255,255)", "rgba(0,0,0,0)")
        self.assertEqual(m_zero, '<span foreground="#000000" fgalpha="1">hi</span>')

        special = 'Rock & Roll <Live> "2026" \'Remix\' 😊'
        m_mid = H.build_pango_markup(special, 7.5, "rgb(255,255,255)", "rgba(255,255,255,0.45)")
        self.assertIn("&amp;", m_mid)
        self.assertIn("&lt;Live&gt;", m_mid)
        self.assertIn("&quot;2026&quot;", m_mid)
        self.assertIn("&apos;Remix&apos;", m_mid)

        try:
            from gi.repository import Pango
        except ImportError:
            return
        ok, _attrs, plain, _accel = Pango.parse_markup(m_mid, -1, "\x00")
        self.assertTrue(ok)
        self.assertEqual(plain, special)

    def test_format_time(self) -> None:
        self.assertEqual(H.format_time(0), "0:00")
        self.assertEqual(H.format_time(-5.2), "0:00")
        self.assertEqual(H.format_time(59.9), "0:59")
        self.assertEqual(H.format_time(65.2), "1:05")
        self.assertEqual(H.format_time(3661), "61:01")
        self.assertEqual(H.format_time(float("nan")), "0:00")
        self.assertEqual(H.format_time(float("inf")), "0:00")


if __name__ == "__main__":
    unittest.main()
