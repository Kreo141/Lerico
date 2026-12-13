from __future__ import annotations

from .chain import default_providers, fetch_lyrics
from .http import HttpClient, ProviderError
from .kugou import KugouProvider
from .lrclib import LrclibProvider
from .netease import NeteaseProvider

__all__ = [
    "HttpClient",
    "KugouProvider",
    "LrclibProvider",
    "NeteaseProvider",
    "ProviderError",
    "default_providers",
    "fetch_lyrics",
]
