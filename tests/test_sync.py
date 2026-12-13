import unittest

from taskbar_lyrics.models import Line, Lyrics, TrackQuery, Word
from taskbar_lyrics.sync import (
    build_state,
    effective_end,
    find_line_index,
    line_progress,
    sung_chars,
)


class TestSync(unittest.TestCase):
    def test_effective_end_sources_and_gap_cap(self) -> None:
        # Uses explicit line.end
        ln1 = Line(start=10.0, text="Hello world", end=13.5)
        self.assertAlmostEqual(effective_end(ln1, next_start=20.0), 13.5)

        # Uses next_start when line.end is None
        ln2 = Line(start=10.0, text="Hello world", end=None)
        self.assertAlmostEqual(effective_end(ln2, next_start=14.2), 14.2)

        # Falls back to start + 5 when both end and next_start are None
        self.assertAlmostEqual(effective_end(ln2, next_start=None), 15.0)

        # Gap cap: > 10.0s gap uses start + clamp(0.07*len + 1.5, 2.0, 10.0)
        short = Line(start=10.0, text="Hi")  # 0.07*2 + 1.5 = 1.64 -> clamped to 2.0
        self.assertAlmostEqual(effective_end(short, next_start=50.0), 12.0)

        medium = Line(start=10.0, text="A" * 50)  # 0.07*50 + 1.5 = 5.0
        self.assertAlmostEqual(effective_end(medium, next_start=50.0), 15.0)

        very_long = Line(start=10.0, text="A" * 200)  # 15.5 -> clamped to 10.0
        self.assertAlmostEqual(effective_end(very_long, next_start=50.0), 20.0)

        # end <= start fallback
        bad = Line(start=10.0, text="Oops", end=9.0)
        self.assertAlmostEqual(effective_end(bad, next_start=None), 10.5)

    def test_line_only_progress(self) -> None:
        ln = Line(start=10.0, text="1234567890", end=14.0)
        self.assertAlmostEqual(sung_chars(ln, 9.0), 0.0)
        self.assertAlmostEqual(line_progress(ln, 9.0), 0.0)
        self.assertAlmostEqual(sung_chars(ln, 12.0), 5.0)
        self.assertAlmostEqual(line_progress(ln, 12.0), 0.5)
        self.assertAlmostEqual(sung_chars(ln, 16.0), 10.0)
        self.assertAlmostEqual(line_progress(ln, 16.0), 1.0)

    def test_word_level_progress(self) -> None:
        words = [
            Word(start=10.0, end=11.0, text="Hello "),  # len 6
            Word(start=11.0, end=13.0, text="world"),   # len 5
        ]
        ln = Line(start=10.0, text="Hello world", words=words)
        self.assertAlmostEqual(sung_chars(ln, 9.5), 0.0)
        self.assertAlmostEqual(sung_chars(ln, 10.5), 3.0)
        self.assertAlmostEqual(sung_chars(ln, 11.0), 6.0)
        self.assertAlmostEqual(sung_chars(ln, 12.0), 8.5)
        self.assertAlmostEqual(line_progress(ln, 12.0), 8.5 / 11.0)
        self.assertAlmostEqual(sung_chars(ln, 13.5), 11.0)
        self.assertAlmostEqual(line_progress(ln, 13.5), 1.0)

    def test_empty_line_progress(self) -> None:
        empty = Line(start=5.0, text="", end=8.0)
        self.assertEqual(sung_chars(empty, 6.0), 0.0)
        self.assertEqual(line_progress(empty, 6.0), 0.0)

    def test_find_line_index(self) -> None:
        lyrics = Lyrics(
            lines=[
                Line(start=1.0, text="one"),
                Line(start=3.0, text="two"),
                Line(start=5.0, text="three"),
            ]
        )
        self.assertEqual(find_line_index(lyrics, 0.5), -1)
        self.assertEqual(find_line_index(lyrics, 1.0), 0)
        self.assertEqual(find_line_index(lyrics, 2.9), 0)
        self.assertEqual(find_line_index(lyrics, 3.0), 1)
        self.assertEqual(find_line_index(lyrics, 10.0), 2)
        self.assertEqual(find_line_index(None, 2.0), -1)

    def test_build_state_schema(self) -> None:
        lyrics = Lyrics(
            lines=[
                Line(
                    start=10.0,
                    text="We're here",
                    words=[
                        Word(start=10.0, end=11.0, text="We're "),
                        Word(start=11.0, end=12.0, text="here"),
                    ],
                ),
                Line(start=15.0, text="Next"),
            ],
            provider="lrclib",
            word_synced=True,
        )
        track = TrackQuery(artist="A", title="T", album="Al", duration=200.0)
        state = build_state(
            seq=7,
            status="Playing",
            player="spotify",
            track=track,
            lyrics_status="found",
            provider="lrclib",
            lyrics=lyrics,
            anchor_pos=10.5,
            anchor_monotonic=1000.0,
            current_pos=10.5,
            rate=1.0,
            offset_ms=500.0,
            art_path="/tmp/cover.png",
            accent_color="#3a8fb7",
        )
        # 10.5 + 0.5s offset = 11.0 -> at start of second word ("We're " = 6/10)
        self.assertEqual(state["version"], 1)
        self.assertEqual(state["seq"], 7)
        self.assertEqual(state["line_index"], 0)
        self.assertEqual(state["line_count"], 2)
        self.assertEqual(state["next_line"], "Next")
        self.assertAlmostEqual(state["position"], 11.0)
        self.assertAlmostEqual(state["offset"], 0.5)
        self.assertAlmostEqual(state["progress"], 0.6)
        self.assertEqual(state["art_path"], "/tmp/cover.png")
        self.assertEqual(state["accent_color"], "#3a8fb7")
        self.assertEqual(state["track"]["art_path"], "/tmp/cover.png")
        self.assertEqual(state["track"]["accent_color"], "#3a8fb7")
        self.assertEqual(
            state["lines"],
            [
                {
                    "index": 0,
                    "start": 10.0,
                    "end": 15.0,
                    "text": "We're here",
                    "words": [[10.0, 11.0, "We're "], [11.0, 12.0, "here"]],
                },
                {
                    "index": 1,
                    "start": 15.0,
                    "end": 20.0,
                    "text": "Next",
                    "words": [],
                },
            ],
        )
        self.assertEqual(state["line"]["end"], 15.0)
        self.assertEqual(
            state["line"]["words"],
            [[10.0, 11.0, "We're "], [11.0, 12.0, "here"]],
        )

        before = build_state(
            seq=8,
            status="Playing",
            player="spotify",
            track=track,
            lyrics_status="found",
            provider="lrclib",
            lyrics=lyrics,
            anchor_pos=2.0,
            anchor_monotonic=1000.0,
            current_pos=2.0,
            rate=1.0,
            offset_ms=0.0,
        )
        self.assertEqual(before["line_index"], -1)
        self.assertIsNone(before["line"])
        self.assertEqual(before["next_line"], "We're here")
        self.assertEqual(before["art_path"], "")
        self.assertEqual(before["accent_color"], "")
        self.assertEqual(len(before["lines"]), 2)

        empty = build_state(
            seq=9,
            status="NoPlayer",
            player="",
            track=None,
            lyrics_status="none",
            provider="",
            lyrics=None,
            anchor_pos=0.0,
            anchor_monotonic=1000.0,
            current_pos=0.0,
            rate=1.0,
        )
        self.assertEqual(empty["lines"], [])
        self.assertEqual(empty["art_path"], "")
        self.assertEqual(empty["track"]["art_path"], "")


if __name__ == "__main__":
    unittest.main()
