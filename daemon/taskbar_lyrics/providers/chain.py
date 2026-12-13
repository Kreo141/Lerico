from __future__ import annotations

import logging
from typing import Iterable, List, Optional, Sequence

from ..models import FetchResult, TrackQuery
from ..query import query_variants
from .http import HttpClient
from .kugou import KugouProvider
from .lrclib import LrclibProvider
from .netease import NeteaseProvider

logger = logging.getLogger(__name__)

_PROVIDER_REGISTRY = {
    "lrclib": LrclibProvider,
    "netease": NeteaseProvider,
    "kugou": KugouProvider,
}


def default_providers(
    names: Sequence[str] = ("lrclib", "netease", "kugou"),
    http: Optional[HttpClient] = None,
) -> List[object]:
    """Instantiate configured lyrics providers in order."""
    client = http or HttpClient()
    providers: List[object] = []
    for name in names:
        key = str(name).strip().lower()
        cls = _PROVIDER_REGISTRY.get(key)
        if cls is None:
            logger.warning("Unknown lyrics provider ignored: %s", name)
            continue
        providers.append(cls(http=client))
    return providers


def fetch_lyrics(
    query: TrackQuery,
    providers: Optional[Iterable[object]] = None,
    timeout: float = 8.0,
) -> FetchResult:
    """Try each provider and query variant in order; return first hit or aggregated miss/error."""
    active_providers = list(providers) if providers is not None else default_providers()
    variants = query_variants(query)
    errors: List[str] = []

    for provider in active_providers:
        provider_name = getattr(provider, "name", provider.__class__.__name__)
        for variant in variants:
            try:
                result = provider.fetch(variant, timeout=timeout)
            except Exception as exc:
                errors.append(f"{provider_name}: {exc}")
                continue

            if result.status in ("found", "instrumental"):
                hit_provider = result.provider or provider_name
                if result.provider is None:
                    result.provider = hit_provider
                logger.info(
                    "Lyrics %s via %s for %s - %s",
                    result.status,
                    hit_provider,
                    query.artist,
                    query.title,
                )
                return result

            if result.status == "error":
                if result.errors:
                    errors.extend(result.errors)
                else:
                    errors.append(f"{provider_name}: unknown error")

    if errors:
        return FetchResult(status="error", errors=errors)
    return FetchResult(status="not_found")
