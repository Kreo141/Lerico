from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Mapping, Optional

DEFAULT_USER_AGENT = "taskbar-lyrics/1.0 (https://github.com/local/taskbar-lyrics)"


class ProviderError(Exception):
    """Error raised by HTTP or provider transport failures."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class HttpClient:
    """Thin urllib wrapper with consistent User-Agent and timeout handling."""

    def __init__(self, user_agent: str = DEFAULT_USER_AGENT) -> None:
        self.user_agent = user_agent

    def _build_url(self, url: str, params: Optional[Mapping[str, Any]]) -> str:
        if not params:
            return url
        filtered = [(k, v) for k, v in params.items() if v is not None]
        if not filtered:
            return url
        query_str = urllib.parse.urlencode(filtered)
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}{query_str}"

    def _build_headers(self, headers: Optional[Mapping[str, str]]) -> Dict[str, str]:
        merged: Dict[str, str] = {"User-Agent": self.user_agent}
        if headers:
            for k, v in headers.items():
                merged[str(k)] = str(v)
        return merged

    def get_bytes(
        self,
        url: str,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = 8.0,
    ) -> bytes:
        full_url = self._build_url(url, params)
        req = urllib.request.Request(full_url, headers=self._build_headers(headers))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"HTTP {exc.code} for {url}: {exc.reason}", status_code=exc.code) from exc
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ProviderError(f"Request failed for {url}: {exc}") from exc

    def get_json(
        self,
        url: str,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = 8.0,
    ) -> Any:
        raw = self.get_bytes(url, params=params, headers=headers, timeout=timeout)
        try:
            text = raw.decode("utf-8", errors="replace")
            return json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Invalid JSON from {url}: {exc}") from exc
