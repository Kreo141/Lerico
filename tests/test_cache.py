from pathlib import Path
import tempfile
import unittest

from taskbar_lyrics.cache import LyricsCache
from taskbar_lyrics.models import FetchResult, Line, Lyrics, TrackQuery


class TestLyricsCache(unittest.TestCase):
    def test_found_and_instrumental_never_expire(self) -> None:
        now = [1000.0]
        with tempfile.TemporaryDirectory() as tmp:
            cache = LyricsCache(root=tmp, negative_ttl=60.0, now=lambda: now[0])

            q1 = TrackQuery(artist="Artist", title="Found Song", duration=180.0)
            lyrics = Lyrics(lines=[Line(start=1.0, text="hi")], provider="lrclib")
            cache.put(q1, FetchResult(status="found", lyrics=lyrics, provider="lrclib"))

            q2 = TrackQuery(artist="Artist", title="Inst Song", duration=200.0)
            cache.put(q2, FetchResult(status="instrumental", provider="lrclib"))

            now[0] += 10_000_000.0
            got1 = cache.get(q1)
            self.assertIsNotNone(got1)
            self.assertEqual(got1.status, "found")
            self.assertEqual(got1.lyrics.lines[0].text, "hi")

            got2 = cache.get(q2)
            self.assertIsNotNone(got2)
            self.assertEqual(got2.status, "instrumental")

    def test_negative_ttl_expiry(self) -> None:
        now = [1000.0]
        with tempfile.TemporaryDirectory() as tmp:
            cache = LyricsCache(root=tmp, negative_ttl=3600.0, now=lambda: now[0])
            q = TrackQuery(artist="Nobody", title="Missing", duration=120.0)
            cache.put(q, FetchResult(status="not_found"))

            now[0] = 4599.0
            hit = cache.get(q)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.status, "not_found")

            now[0] = 4600.0
            self.assertIsNone(cache.get(q))

    def test_errors_not_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = LyricsCache(root=tmp)
            q = TrackQuery(artist="Artist", title="Err Song", duration=150.0)
            cache.put(q, FetchResult(status="error", errors=["timeout"]))
            self.assertIsNone(cache.get(q))
            entry = Path(tmp) / "lyrics" / f"{q.cache_key()}.json"
            self.assertFalse(entry.exists())

    def test_corrupt_entry_ignored_and_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = LyricsCache(root=tmp)
            q = TrackQuery(artist="A", title="B", duration=100.0)
            cache.lyrics_dir.mkdir(parents=True, exist_ok=True)
            entry = cache.lyrics_dir / f"{q.cache_key()}.json"
            entry.write_text("{corrupt json", encoding="utf-8")

            self.assertIsNone(cache.get(q))
            self.assertFalse(entry.exists())

    def test_invalidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = LyricsCache(root=tmp)
            q = TrackQuery(artist="A", title="B", duration=100.0)
            cache.put(q, FetchResult(status="not_found"))
            self.assertTrue(cache.invalidate(q))
            self.assertFalse(cache.invalidate(q))
            self.assertIsNone(cache.get(q))


if __name__ == "__main__":
    unittest.main()
