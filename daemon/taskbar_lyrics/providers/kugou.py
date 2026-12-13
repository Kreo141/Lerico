from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional, Tuple

from ..lrc import decode_krc, filter_credits, parse_krc, parse_lrc
from ..models import FetchResult, TrackQuery
from ..query import score_candidate
from .http import HttpClient


class KugouProvider:
    name = "kugou"

    _SEARCH_URL = "https://lyrics.kugou.com/search"
    _DOWNLOAD_URL = "https://lyrics.kugou.com/download"

    def __init__(self, http: Optional[HttpClient] = None) -> None:
        self.http = http or HttpClient()

    def _search_candidates(self, keyword: str, duration_s: float, timeout: float) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "ver": 1,
            "man": "yes",
            "client": "pc",
            "keyword": keyword,
        }
        if duration_s > 0:
            params["duration"] = int(round(duration_s * 1000))
        data = self.http.get_json(self._SEARCH_URL, params=params, timeout=timeout)
        if not isinstance(data, dict):
            return []
        cands = data.get("candidates")
        return [c for c in cands if isinstance(c, dict)] if isinstance(cands, list) else []

    def _score_candidates(self, candidates: List[Dict[str, Any]], query: TrackQuery) -> List[Tuple[float, Dict[str, Any]]]:
        ranked: List[Tuple[float, Dict[str, Any]]] = []
        for cand in candidates:
            if not cand.get("id") or not cand.get("accesskey"):
                continue
            title = str(cand.get("song") or "")
            artist = str(cand.get("singer") or "")
            try:
                dur_ms = float(cand.get("duration") or 0)
            except (TypeError, ValueError):
                dur_ms = 0.0
            score = score_candidate(query, title, artist, dur_ms / 1000.0)
            if score is not None:
                ranked.append((score, cand))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return ranked

    def _decode_lrc_content(self, content: str) -> str:
        if "[" in content and "\n" in content:
            return content
        try:
            decoded = base64.b64decode(content, validate=True).decode("utf-8", errors="replace")
            if "[" in decoded:
                return decoded
        except Exception:
            pass
        return content

    def _try_candidate(self, cand: Dict[str, Any], query: TrackQuery, timeout: float, errors: List[str]) -> Optional[FetchResult]:
        base_params = {
            "ver": 1,
            "client": "pc",
            "id": cand["id"],
            "accesskey": cand["accesskey"],
            "charset": "utf8",
        }

        # 1. Try KRC (word-synced)
        try:
            krc_resp = self.http.get_json(
                self._DOWNLOAD_URL,
                params={**base_params, "fmt": "krc"},
                timeout=timeout,
            )
            content = krc_resp.get("content") if isinstance(krc_resp, dict) else None
            if content:
                decoded_krc = decode_krc(str(content))
                lyrics = filter_credits(parse_krc(decoded_krc, provider=self.name), query.title, query.artist)
                if lyrics.lines:
                    return FetchResult(status="found", lyrics=lyrics, provider=self.name)
        except Exception as exc:
            errors.append(f"kugou krc({cand['id']}): {exc}")

        # 2. Fallback to LRC
        try:
            lrc_resp = self.http.get_json(
                self._DOWNLOAD_URL,
                params={**base_params, "fmt": "lrc"},
                timeout=timeout,
            )
            content = lrc_resp.get("content") if isinstance(lrc_resp, dict) else None
            if content:
                lrc_text = self._decode_lrc_content(str(content))
                lyrics = filter_credits(parse_lrc(lrc_text, provider=self.name), query.title, query.artist)
                if lyrics.lines:
                    return FetchResult(status="found", lyrics=lyrics, provider=self.name)
        except Exception as exc:
            errors.append(f"kugou lrc({cand['id']}): {exc}")

        return None

    def fetch(self, query: TrackQuery, timeout: float = 8.0) -> FetchResult:
        if not query.title:
            return FetchResult(status="not_found")

        errors: List[str] = []
        keywords = []
        if query.artist:
            keywords.append(f"{query.artist} - {query.title}")
            if "," in query.artist:
                first_artist = query.artist.split(",", 1)[0].strip()
                if first_artist:
                    keywords.append(f"{first_artist} - {query.title}")
        else:
            keywords.append(query.title)

        ranked: List[Tuple[float, Dict[str, Any]]] = []
        for kw in keywords:
            try:
                cands = self._search_candidates(kw, query.duration, timeout)
            except Exception as exc:
                errors.append(f"kugou search: {exc}")
                continue
            ranked = self._score_candidates(cands, query)
            if ranked:
                break

        if not ranked:
            if errors:
                return FetchResult(status="error", errors=errors)
            return FetchResult(status="not_found")

        for _, cand in ranked[:3]:
            res = self._try_candidate(cand, query, timeout, errors)
            if res is not None:
                return res

        if errors:
            return FetchResult(status="error", errors=errors)
        return FetchResult(status="not_found")
