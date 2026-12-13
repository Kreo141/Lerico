from __future__ import annotations

import unittest
from typing import List

from taskbar_lyrics.models import FetchResult, Line, Lyrics, TrackQuery
from taskbar_lyrics.providers.chain import default_providers, fetch_lyrics


class StubProvider:
    def __init__(self, name: str, responses: List[FetchResult] | Exception) -> None:
        self.name = name
        self._responses = responses
        self.calls: List[TrackQuery] = []

    def fetch(self, query: TrackQuery, timeout: float = 8.0) -> FetchResult:
        self.calls.append(query)
        if isinstance(self._responses, Exception):
            raise self._responses
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


class TestChain(unittest.TestCase):
    def test_default_providers(self) -> None:
        provs = default_providers()
        self.assertEqual([p.name for p in provs], ["lrclib", "netease", "kugou"])

    def test_lrclib_hit_short_circuits_netease(self) -> None:
        hit = FetchResult(
            status="found",
            lyrics=Lyrics(lines=[Line(1.0, "Hello")], provider="lrclib"),
            provider="lrclib",
        )
        lrclib = StubProvider("lrclib", [hit])
        netease = StubProvider("netease", [FetchResult(status="not_found")])
        res = fetch_lyrics(TrackQuery("Artist", "Song"), providers=[lrclib, netease])
        self.assertEqual(res.status, "found")
        self.assertEqual(res.provider, "lrclib")
        self.assertEqual(len(netease.calls), 0)

    def test_lrclib_error_falls_back_to_netease(self) -> None:
        lrclib = StubProvider("lrclib", RuntimeError("boom"))
        hit = FetchResult(
            status="found",
            lyrics=Lyrics(lines=[Line(1.0, "Hello")], provider="netease"),
            provider="netease",
        )
        netease = StubProvider("netease", [hit])
        res = fetch_lyrics(TrackQuery("Artist", "Song"), providers=[lrclib, netease])
        self.assertEqual(res.status, "found")
        self.assertEqual(res.provider, "netease")
        self.assertEqual(len(netease.calls), 1)

    def test_all_miss_returns_not_found(self) -> None:
        p1 = StubProvider("lrclib", [FetchResult(status="not_found")])
        p2 = StubProvider("netease", [FetchResult(status="not_found")])
        res = fetch_lyrics(TrackQuery("Artist", "Song (Official Video)"), providers=[p1, p2])
        self.assertEqual(res.status, "not_found")
        self.assertEqual(len(p1.calls), 2)
        self.assertEqual(len(p2.calls), 2)

    def test_error_plus_miss_returns_error(self) -> None:
        p1 = StubProvider("lrclib", [FetchResult(status="error", errors=["lrclib timeout"])])
        p2 = StubProvider("netease", [FetchResult(status="not_found")])
        res = fetch_lyrics(TrackQuery("Artist", "Song"), providers=[p1, p2])
        self.assertEqual(res.status, "error")
        self.assertIn("lrclib timeout", res.errors)


if __name__ == "__main__":
    unittest.main()
