from __future__ import annotations

import json
from pathlib import Path
import unittest
from typing import Any, Dict, List, Mapping, Optional, Tuple

try:
    import yaml as _yaml  # noqa: F401
    HAVE_YAML = True
except ImportError:
    HAVE_YAML = False

from taskbar_lyrics.models import TrackQuery
from taskbar_lyrics.providers.http import ProviderError
from taskbar_lyrics.providers.kugou import KugouProvider
from taskbar_lyrics.providers.lrclib import LrclibProvider
from taskbar_lyrics.providers.netease import NeteaseProvider

FIXTURES = Path(__file__).parent / "fixtures"


def _load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeHttp:
    def __init__(self, routes: List[Tuple[str, Any]]) -> None:
        self.routes = routes
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def get_json(
        self,
        url: str,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = 8.0,
    ) -> Any:
        p = dict(params or {})
        self.calls.append((url, p))
        for pattern, response in self.routes:
            if pattern in url:
                if callable(response):
                    val = response(url, p)
                    if isinstance(val, Exception):
                        raise val
                    return val
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"Unexpected HTTP URL: {url} params={p}")


class TestProviders(unittest.TestCase):
    @unittest.skipUnless(HAVE_YAML, "PyYAML not available")
    def test_lrclib_get_with_wordsync(self) -> None:
        get_data = _load_fixture("a_lrclib_get.json")
        http = FakeHttp([("/api/get", get_data)])
        provider = LrclibProvider(http=http)
        q = TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=214.0)
        res = provider.fetch(q)
        self.assertEqual(res.status, "found")
        self.assertEqual(res.provider, "lrclib")
        assert res.lyrics is not None
        self.assertTrue(res.lyrics.word_synced)
        self.assertGreater(len(res.lyrics.lines), 20)

    def test_lrclib_404_falls_back_to_search(self) -> None:
        search_data = _load_fixture("a_lrclib_search.json")

        def handler(url: str, params: Dict[str, Any]) -> Any:
            if "/api/get" in url:
                return ProviderError("HTTP 404", status_code=404)
            if "track_name" in params:
                return []
            return search_data

        http = FakeHttp([("/api/get", handler), ("/api/search", handler)])
        provider = LrclibProvider(http=http)
        q = TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=214.0)
        res = provider.fetch(q)
        self.assertEqual(res.status, "found")
        self.assertEqual(len(http.calls), 3)

    def test_lrclib_instrumental_and_error_and_miss(self) -> None:
        http_inst = FakeHttp([
            ("/api/get", {"id": 1, "trackName": "Orion", "artistName": "Metallica", "duration": 507, "instrumental": True}),
        ])
        res_inst = LrclibProvider(http=http_inst).fetch(TrackQuery("Metallica", "Orion", duration=507.0))
        self.assertEqual(res_inst.status, "instrumental")
        assert res_inst.lyrics is not None
        self.assertTrue(res_inst.lyrics.instrumental)

        http_miss = FakeHttp([("/api/search", [])])
        res_miss = LrclibProvider(http=http_miss).fetch(TrackQuery("Nobody", "Nothing", duration=0.0))
        self.assertEqual(res_miss.status, "not_found")

        http_err = FakeHttp([("/api/search", ProviderError("timeout"))])
        res_err = LrclibProvider(http=http_err).fetch(TrackQuery("Nobody", "Nothing", duration=0.0))
        self.assertEqual(res_err.status, "error")
        self.assertTrue(res_err.errors)

    def test_netease_prefers_yrc_and_falls_back_to_lrc(self) -> None:
        search_data = _load_fixture("a_netease_search.json")
        lyric_data = _load_fixture("a_netease_lyric.json")

        http = FakeHttp([
            ("cloudsearch/pc", search_data),
            ("lyric/v1", lyric_data),
        ])
        q = TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=214.0)
        res = NeteaseProvider(http=http).fetch(q)
        self.assertEqual(res.status, "found")
        self.assertEqual(res.provider, "netease")
        assert res.lyrics is not None
        self.assertTrue(res.lyrics.word_synced)

        # Without yrc, falls back to lrc
        lrc_only = dict(lyric_data)
        lrc_only["yrc"] = {"lyric": ""}
        http2 = FakeHttp([("cloudsearch/pc", search_data), ("lyric/v1", lrc_only)])
        res2 = NeteaseProvider(http=http2).fetch(q)
        self.assertEqual(res2.status, "found")
        assert res2.lyrics is not None
        self.assertFalse(res2.lyrics.word_synced)
        self.assertGreater(len(res2.lyrics.lines), 20)

    def test_kugou_krc_and_lrc_fallback(self) -> None:
        search_data = _load_fixture("a_kugou_search.json")
        krc_data = _load_fixture("a_kugou_download_krc.json")
        lrc_data = _load_fixture("a_kugou_download_lrc.json")

        def dl_ok(url: str, params: Dict[str, Any]) -> Any:
            return krc_data if params.get("fmt") == "krc" else lrc_data

        http = FakeHttp([("lyrics.kugou.com/search", search_data), ("lyrics.kugou.com/download", dl_ok)])
        q = TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=213.0)
        res = KugouProvider(http=http).fetch(q)
        self.assertEqual(res.status, "found")
        self.assertEqual(res.provider, "kugou")
        assert res.lyrics is not None
        self.assertTrue(res.lyrics.word_synced)
        self.assertFalse(res.lyrics.lines[0].text.startswith("Never Gonna Give You Up -"))

        # KRC fails -> falls back to LRC
        def dl_krc_fail(url: str, params: Dict[str, Any]) -> Any:
            if params.get("fmt") == "krc":
                return ProviderError("krc unavailable")
            return lrc_data

        http2 = FakeHttp([("lyrics.kugou.com/search", search_data), ("lyrics.kugou.com/download", dl_krc_fail)])
        res2 = KugouProvider(http=http2).fetch(q)
        self.assertEqual(res2.status, "found")
        assert res2.lyrics is not None
        self.assertFalse(res2.lyrics.word_synced)
        self.assertGreater(len(res2.lyrics.lines), 20)
        self.assertFalse(res2.lyrics.lines[0].text.startswith("Never Gonna Give You Up -"))


if __name__ == "__main__":
    unittest.main()
