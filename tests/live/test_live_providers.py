from __future__ import annotations

import os
import unittest

from taskbar_lyrics.models import TrackQuery
from taskbar_lyrics.providers import KugouProvider, LrclibProvider, NeteaseProvider

SONGS = [
    TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=214.0),
    TrackQuery(artist="Queen", title="Bohemian Rhapsody", duration=354.0),
    TrackQuery(artist="Daft Punk", title="Get Lucky", duration=369.0),
]


@unittest.skipUnless(os.environ.get("TASKBAR_LYRICS_LIVE") == "1", "Set TASKBAR_LYRICS_LIVE=1 to run live provider tests")
class TestLiveProviders(unittest.TestCase):
    def test_all_providers_find_all_three_songs(self) -> None:
        providers = [LrclibProvider(), NeteaseProvider(), KugouProvider()]
        for provider in providers:
            for song in SONGS:
                with self.subTest(provider=provider.name, song=f"{song.artist} - {song.title}"):
                    res = provider.fetch(song, timeout=10.0)
                    self.assertEqual(
                        res.status,
                        "found",
                        msg=f"{provider.name} failed for {song.artist} - {song.title}: status={res.status} errors={res.errors}",
                    )
                    self.assertIsNotNone(res.lyrics)
                    assert res.lyrics is not None
                    self.assertGreater(len(res.lyrics.lines), 10)


if __name__ == "__main__":
    unittest.main()
