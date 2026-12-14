from __future__ import annotations

from pathlib import Path
import unittest
from unittest import mock

try:
    import yaml as _yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:
    HAVE_YAML = False

from taskbar_lyrics import lrc
from taskbar_lyrics.lrc import (
    decode_krc,
    filter_credits,
    parse_krc,
    parse_lrc,
    parse_lyricsfile,
    parse_yrc,
)
from taskbar_lyrics.models import Line, Lyrics, Word

FIXTURES = Path(__file__).parent / "fixtures"


class TestLrcParsers(unittest.TestCase):
    def _assert_invariants(self, lyrics: Lyrics) -> None:
        starts = [ln.start for ln in lyrics.lines]
        self.assertEqual(starts, sorted(starts))
        for ln in lyrics.lines:
            if ln.words:
                self.assertEqual(ln.text, "".join(w.text for w in ln.words))

    def test_standard_lrc_multi_stamp_offset_and_empty_line(self) -> None:
        text = (FIXTURES / "a_sample.lrc").read_text(encoding="utf-8")
        lyrics = parse_lrc(text, provider="test")
        self._assert_invariants(lyrics)
        self.assertFalse(lyrics.word_synced)
        self.assertEqual(lyrics.provider, "test")
        # Sorted by start, with offset +500ms shifting timestamps 0.5s earlier
        self.assertEqual(len(lyrics.lines), 5)
        self.assertAlmostEqual(lyrics.lines[0].start, 9.5)
        self.assertEqual(lyrics.lines[0].text, "Repeated chorus line")
        self.assertAlmostEqual(lyrics.lines[1].start, 14.75)
        self.assertAlmostEqual(lyrics.lines[2].start, 19.5)
        self.assertAlmostEqual(lyrics.lines[3].start, 24.5)
        self.assertEqual(lyrics.lines[3].text, "")
        self.assertAlmostEqual(lyrics.lines[4].start, 30.0)
        self.assertEqual(lyrics.lines[4].text, "Repeated chorus line")

    def test_negative_offset_and_crlf(self) -> None:
        raw = "[offset:-500]\r\n[00:01.00]Hello   \r\n"
        lyrics = parse_lrc(raw)
        self._assert_invariants(lyrics)
        self.assertEqual(len(lyrics.lines), 1)
        self.assertAlmostEqual(lyrics.lines[0].start, 1.5)
        self.assertEqual(lyrics.lines[0].text, "Hello")

    def test_enhanced_a2_word_stamps(self) -> None:
        text = (FIXTURES / "a_sample_a2.lrc").read_text(encoding="utf-8")
        lyrics = parse_lrc(text, provider="a2")
        self._assert_invariants(lyrics)
        self.assertTrue(lyrics.word_synced)
        self.assertEqual(len(lyrics.lines), 3)

        line0 = lyrics.lines[0]
        self.assertEqual(line0.text, "We're no strangers to love")
        self.assertAlmostEqual(line0.end or 0.0, 14.0)
        self.assertEqual([w.text for w in line0.words], ["We're ", "no ", "strangers ", "to ", "love"])
        self.assertAlmostEqual(line0.words[-1].start, 13.20)
        self.assertAlmostEqual(line0.words[-1].end, 14.00)

        # Second line has no trailing stamp -> last word ends at next line start (20.00)
        line1 = lyrics.lines[1]
        self.assertEqual(line1.text, "You know the rules")
        self.assertIsNone(line1.end)
        self.assertAlmostEqual(line1.words[-1].start, 17.10)
        self.assertAlmostEqual(line1.words[-1].end, 20.00)

        # Third line is last line and has text before first <stamp>
        line2 = lyrics.lines[2]
        self.assertEqual(line2.words[0].text, "Final line with no trailing stamp ")
        self.assertAlmostEqual(line2.words[0].start, 20.00)
        self.assertAlmostEqual(line2.words[0].end, 20.50)
        self.assertEqual(line2.words[1].text, "end")
        self.assertAlmostEqual(line2.words[1].start, 20.50)
        self.assertAlmostEqual(line2.words[1].end, 21.50)

    @unittest.skipUnless(HAVE_YAML, "PyYAML not available")
    def test_parse_lyricsfile_live_fixture(self) -> None:
        yaml_text = (FIXTURES / "a_sample_lyricsfile.yaml").read_text(encoding="utf-8")
        lyrics = parse_lyricsfile(yaml_text, provider="lrclib")
        self.assertIsNotNone(lyrics)
        assert lyrics is not None
        self._assert_invariants(lyrics)
        self.assertTrue(lyrics.word_synced)
        self.assertGreater(len(lyrics.lines), 30)
        # Ensure YAML 1.1 'on' boolean bug does not corrupt "goin' on"
        joined_all = "\n".join(ln.text for ln in lyrics.lines)
        self.assertIn("goin' on", joined_all)
        self.assertNotIn("True", joined_all)

    @unittest.skipUnless(HAVE_YAML, "PyYAML not available")
    def test_parse_lyricsfile_yaml_bool_word_recovery(self) -> None:
        sample = """
version: '1.0'
lines:
- text: What's been going on
  start_ms: 1000
  end_ms: 3000
  words:
  - text: 'What''s '
    start_ms: 1000
  - text: 'been '
    start_ms: 1400
  - text: 'going '
    start_ms: 1800
  - text: on
    start_ms: 2300
"""
        lyrics = parse_lyricsfile(sample, provider="lrclib")
        self.assertIsNotNone(lyrics)
        assert lyrics is not None
        self._assert_invariants(lyrics)
        self.assertEqual(lyrics.lines[0].text, "What's been going on")
        self.assertEqual([w.text for w in lyrics.lines[0].words], ["What's ", "been ", "going ", "on"])

    def test_parse_lyricsfile_malformed_and_missing_yaml(self) -> None:
        self.assertIsNone(parse_lyricsfile("not: [valid: yaml"))
        self.assertIsNone(parse_lyricsfile("just a string"))
        self.assertIsNone(parse_lyricsfile("lines: 123"))
        with mock.patch.object(lrc, "yaml", None):
            self.assertIsNone(parse_lyricsfile("lines: []"))

    def test_parse_yrc_live_fixture(self) -> None:
        yrc_text = (FIXTURES / "a_sample_yrc.txt").read_text(encoding="utf-8")
        lyrics = parse_yrc(yrc_text)
        self._assert_invariants(lyrics)
        self.assertTrue(lyrics.word_synced)
        self.assertEqual(lyrics.provider, "netease")
        self.assertGreaterEqual(len(lyrics.lines), 8)
        self.assertEqual(lyrics.lines[0].text, "We're no strangers to love")
        self.assertGreater(len(lyrics.lines[0].words), 3)

    def test_decode_and_parse_krc_live_fixture(self) -> None:
        b64_content = (FIXTURES / "a_sample_krc.b64").read_text(encoding="utf-8").strip()
        decoded = decode_krc(b64_content)
        self.assertIn("[ar:Rick Astley]", decoded)
        lyrics = parse_krc(decoded)
        self._assert_invariants(lyrics)
        self.assertTrue(lyrics.word_synced)
        self.assertEqual(lyrics.provider, "kugou")
        self.assertGreater(len(lyrics.lines), 40)

        # Verify relative word offsets were added to line start
        first = lyrics.lines[0]
        self.assertAlmostEqual(first.words[0].start, first.start)

        # Filter credits removes banner + Lyrics by / Composed by
        filtered = filter_credits(lyrics, title="Never Gonna Give You Up", artist="Rick Astley")
        self._assert_invariants(filtered)
        self.assertFalse(filtered.lines[0].text.startswith("Never Gonna Give You Up -"))
        self.assertFalse(any(ln.text.startswith("Lyrics by") for ln in filtered.lines))
        self.assertFalse(any(ln.text.startswith("Composed by") for ln in filtered.lines))

    def test_decode_krc_invalid_header(self) -> None:
        import base64

        bad = base64.b64encode(b"bad1xxxx").decode("ascii")
        with self.assertRaises(ValueError):
            decode_krc(bad)

    def test_filter_credits_and_word_synced_invariant(self) -> None:
        lines = [
            Line(start=0.0, text="Bohemian Rhapsody (Remastered 2011) - Queen"),
            Line(start=1.0, text="作词 : Freddie Mercury"),
            Line(start=2.0, text="Composed by: Freddie Mercury"),
            Line(
                start=3.0,
                text="Is this the real life",
                words=[Word(3.0, 3.5, "Is "), Word(3.5, 4.0, "this the real life")],
            ),
            Line(start=5.0, text="Is this just fantasy"),
        ]
        lyrics = Lyrics(lines=lines, provider="kugou", word_synced=False)
        res = filter_credits(lyrics, title="Bohemian Rhapsody", artist="Queen")
        self.assertEqual(len(res.lines), 2)
        self.assertEqual(res.lines[0].text, "Is this the real life")
        # 1 out of 2 non-empty lines has words -> 50% -> word_synced True
        self.assertTrue(res.word_synced)

    def test_bom_prefixed_lrc_offset_and_first_line(self) -> None:
        with_offset = parse_lrc("\ufeff[offset:1000]\n[00:05.00]Line 1\n[00:10.00]Line 2\n")
        self._assert_invariants(with_offset)
        self.assertEqual([(ln.start, ln.text) for ln in with_offset.lines], [(4.0, "Line 1"), (9.0, "Line 2")])

        first_line = parse_lrc("\ufeff[00:01.00]First\n[00:02.00]Second\n")
        self._assert_invariants(first_line)
        self.assertEqual([(ln.start, ln.text) for ln in first_line.lines], [(1.0, "First"), (2.0, "Second")])

    def test_bom_prefixed_yrc_and_krc(self) -> None:
        yrc = parse_yrc("\ufeff[1000,500](1000,500,0)Hello\n[2000,500](2000,500,0)World\n")
        self._assert_invariants(yrc)
        self.assertEqual([(ln.start, ln.text) for ln in yrc.lines], [(1.0, "Hello"), (2.0, "World")])

        krc = parse_krc("\ufeff[1000,500]<0,500,0>Hello\n[2000,500]<0,500,0>World\n")
        self._assert_invariants(krc)
        self.assertEqual([(ln.start, ln.text) for ln in krc.lines], [(1.0, "Hello"), (2.0, "World")])

    @unittest.skipUnless(HAVE_YAML, "PyYAML not available")
    def test_parse_lyricsfile_rejects_non_finite(self) -> None:
        samples = [
            "lines:\n  - start_ms: .nan\n    text: hi\n",
            "lines:\n  - start_ms: .inf\n    text: hi\n",
            "lines:\n  - start_ms: -.inf\n    text: hi\n",
            "lines:\n  - start_ms: 1000\n    end_ms: .inf\n    text: hi\n",
            "lines:\n  - start_ms: 1000\n    text: hi\n    words:\n      - start_ms: .nan\n        text: hi\n",
            "lines:\n  - start_ms: 1000\n    text: hi\n    words:\n      - start_ms: 1000\n        end_ms: .inf\n        text: hi\n",
        ]
        for sample in samples:
            self.assertIsNone(parse_lyricsfile(sample))


if __name__ == "__main__":
    unittest.main()
