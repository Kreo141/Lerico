from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..lrc import parse_lrc, parse_lyricsfile
from ..models import FetchResult, Lyrics, TrackQuery
from ..query import score_candidate
from .http import HttpClient, ProviderError


class LrclibProvider:
    name = "lrclib"

    def __init__(
        self,
        http: Optional[HttpClient] = None,
        base_url: str = "https://lrclib.net",
    ) -> None:
        self.http = http or HttpClient()
        self.base_url = base_url.rstrip("/")

    def _extract_result(self, item: Dict[str, Any]) -> Optional[FetchResult]:
        if item.get("instrumental"):
            lyrics = Lyrics(lines=[], provider=self.name, word_synced=False, instrumental=True)
            return FetchResult(status="instrumental", lyrics=lyrics, provider=self.name)

        lyrics: Optional[Lyrics] = None
        if item.get("hasWordSync") and item.get("lyricsfile"):
            parsed = parse_lyricsfile(str(item["lyricsfile"]), provider=self.name)
            if parsed is not None and parsed.lines:
                lyrics = parsed

        if lyrics is None and item.get("syncedLyrics"):
            parsed_lrc = parse_lrc(str(item["syncedLyrics"]), provider=self.name)
            if parsed_lrc.lines:
                lyrics = parsed_lrc

        if lyrics is None and item.get("lyricsfile"):
            parsed_yaml = parse_lyricsfile(str(item["lyricsfile"]), provider=self.name)
            if parsed_yaml is not None and parsed_yaml.lines:
                lyrics = parsed_yaml

        if lyrics is not None:
            return FetchResult(status="found", lyrics=lyrics, provider=self.name)
        return None

    def _pick_from_search(self, items: Any, query: TrackQuery) -> Optional[FetchResult]:
        if not isinstance(items, list):
            return None

        scored: List[Tuple[Tuple[float, int, int], Dict[str, Any]]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            has_usable = bool(
                item.get("instrumental")
                or item.get("syncedLyrics")
                or item.get("lyricsfile")
            )
            if not has_usable:
                continue

            title = str(item.get("trackName") or item.get("name") or "")
            artist = str(item.get("artistName") or "")
            try:
                duration = float(item.get("duration") or 0.0)
            except (TypeError, ValueError):
                duration = 0.0

            score = score_candidate(query, title, artist, duration)
            if score is None:
                continue

            has_ws = 1 if (item.get("hasWordSync") and item.get("lyricsfile")) else 0
            has_sync = 1 if item.get("syncedLyrics") else 0
            scored.append(((score, has_ws, has_sync), item))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        for _, item in scored:
            result = self._extract_result(item)
            if result is not None:
                return result
        return None

    def fetch(self, query: TrackQuery, timeout: float = 8.0) -> FetchResult:
        errors: List[str] = []

        # 1. Exact lookup when duration is known
        if query.duration > 0:
            params: Dict[str, Any] = {
                "track_name": query.title,
                "artist_name": query.artist,
                "duration": round(query.duration),
            }
            if query.album:
                params["album_name"] = query.album
            try:
                data = self.http.get_json(f"{self.base_url}/api/get", params=params, timeout=timeout)
                if isinstance(data, dict):
                    res = self._extract_result(data)
                    if res is not None:
                        return res
            except ProviderError as exc:
                if exc.status_code != 404:
                    errors.append(f"lrclib /api/get: {exc}")
            except Exception as exc:
                errors.append(f"lrclib /api/get: {exc}")

        # 2. Structured search with track_name + artist_name
        if query.title and query.artist:
            try:
                items = self.http.get_json(
                    f"{self.base_url}/api/search",
                    params={"track_name": query.title, "artist_name": query.artist},
                    timeout=timeout,
                )
                res = self._pick_from_search(items, query)
                if res is not None:
                    return res
            except Exception as exc:
                errors.append(f"lrclib /api/search(track+artist): {exc}")

        # 3. Free-text fallback search with q=
        q_str = f"{query.title} {query.artist}".strip()
        if q_str:
            try:
                items = self.http.get_json(
                    f"{self.base_url}/api/search",
                    params={"q": q_str},
                    timeout=timeout,
                )
                res = self._pick_from_search(items, query)
                if res is not None:
                    return res
            except Exception as exc:
                errors.append(f"lrclib /api/search(q): {exc}")

        if errors:
            return FetchResult(status="error", errors=errors)
        return FetchResult(status="not_found")
