from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..lrc import filter_credits, parse_lrc, parse_yrc
from ..models import FetchResult, Lyrics, TrackQuery
from ..query import score_candidate
from .http import HttpClient


class NeteaseProvider:
    name = "netease"

    _HEADERS = {"Referer": "https://music.163.com/"}
    _SEARCH_URL = "https://music.163.com/api/cloudsearch/pc"
    _LYRIC_URL = "https://music.163.com/api/song/lyric/v1"

    def __init__(self, http: Optional[HttpClient] = None) -> None:
        self.http = http or HttpClient()

    def _score_songs(self, songs: Any, query: TrackQuery) -> List[Tuple[float, Dict[str, Any]]]:
        if not isinstance(songs, list):
            return []
        ranked: List[Tuple[float, Dict[str, Any]]] = []
        for song in songs:
            if not isinstance(song, dict) or song.get("id") is None:
                continue
            title = str(song.get("name") or "")
            artists_raw = song.get("ar") or song.get("artists") or []
            artist = ", ".join(
                str(a.get("name") or "").strip()
                for a in artists_raw
                if isinstance(a, dict) and a.get("name")
            )
            try:
                dur_ms = float(song.get("dt") or song.get("duration") or 0)
            except (TypeError, ValueError):
                dur_ms = 0.0
            score = score_candidate(query, title, artist, dur_ms / 1000.0)
            if score is not None:
                ranked.append((score, song))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return ranked

    def _parse_lyric_payload(self, payload: Any, query: TrackQuery) -> Optional[FetchResult]:
        if not isinstance(payload, dict):
            return None

        yrc_text = str((payload.get("yrc") or {}).get("lyric") or "") if isinstance(payload.get("yrc"), dict) else ""
        if yrc_text:
            lyrics = filter_credits(parse_yrc(yrc_text, provider=self.name), query.title, query.artist)
            if lyrics.lines:
                return FetchResult(status="found", lyrics=lyrics, provider=self.name)

        lrc_text = str((payload.get("lrc") or {}).get("lyric") or "") if isinstance(payload.get("lrc"), dict) else ""
        if lrc_text:
            lyrics = filter_credits(parse_lrc(lrc_text, provider=self.name), query.title, query.artist)
            if lyrics.lines:
                return FetchResult(status="found", lyrics=lyrics, provider=self.name)

        if payload.get("pureMusic"):
            lyrics = Lyrics(lines=[], provider=self.name, word_synced=False, instrumental=True)
            return FetchResult(status="instrumental", lyrics=lyrics, provider=self.name)

        return None

    def fetch(self, query: TrackQuery, timeout: float = 8.0) -> FetchResult:
        errors: List[str] = []
        search_term = f"{query.title} {query.artist}".strip()
        if not search_term:
            return FetchResult(status="not_found")

        try:
            search_data = self.http.get_json(
                self._SEARCH_URL,
                params={"s": search_term, "type": 1, "limit": 10},
                headers=self._HEADERS,
                timeout=timeout,
            )
        except Exception as exc:
            return FetchResult(status="error", errors=[f"netease search: {exc}"])

        songs = (
            search_data.get("result", {}).get("songs", [])
            if isinstance(search_data, dict) and isinstance(search_data.get("result"), dict)
            else []
        )
        ranked = self._score_songs(songs, query)
        if not ranked:
            return FetchResult(status="not_found")

        for _, song in ranked[:3]:
            try:
                lyric_data = self.http.get_json(
                    self._LYRIC_URL,
                    params={"id": song["id"], "lv": 1, "yv": 1, "tv": 1, "kv": 1},
                    headers=self._HEADERS,
                    timeout=timeout,
                )
                res = self._parse_lyric_payload(lyric_data, query)
                if res is not None:
                    return res
            except Exception as exc:
                errors.append(f"netease lyric/v1({song['id']}): {exc}")

        if errors:
            return FetchResult(status="error", errors=errors)
        return FetchResult(status="not_found")
