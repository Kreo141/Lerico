from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import Callable, Optional, Union

from .models import FetchResult, Lyrics, TrackQuery

logger = logging.getLogger(__name__)

DEFAULT_CACHE_ROOT = Path.home() / ".cache" / "taskbar-lyrics"


class LyricsCache:
    """Disk-backed JSON cache for lyrics lookups with negative-result TTL and atomic writes."""

    SCHEMA_VERSION = 1

    def __init__(
        self,
        root: Optional[Union[str, Path]] = None,
        negative_ttl: float = 86400.0,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.root = Path(root).expanduser() if root is not None else DEFAULT_CACHE_ROOT
        self.lyrics_dir = self.root / "lyrics"
        self.negative_ttl = max(0.0, float(negative_ttl))
        self._now = now

    def _entry_path(self, query: TrackQuery) -> Path:
        return self.lyrics_dir / f"{query.cache_key()}.json"

    def _remove_corrupt(self, path: Path) -> None:
        try:
            path.unlink()
        except OSError:
            pass

    def get(self, query: TrackQuery) -> Optional[FetchResult]:
        """Return cached FetchResult if present and unexpired, or None."""
        path = self._entry_path(query)
        if not path.exists():
            return None

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.warning("Ignoring corrupt cache file %s: %s", path, exc)
            self._remove_corrupt(path)
            return None

        if not isinstance(data, dict) or data.get("v") != self.SCHEMA_VERSION:
            self._remove_corrupt(path)
            return None

        status = data.get("status")
        provider = data.get("provider")
        provider_str = str(provider) if provider is not None else None

        if status == "found":
            raw_lyrics = data.get("lyrics")
            if not isinstance(raw_lyrics, dict):
                self._remove_corrupt(path)
                return None
            try:
                lyrics = Lyrics.from_dict(raw_lyrics)
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("Ignoring malformed lyrics payload in %s: %s", path, exc)
                self._remove_corrupt(path)
                return None
            return FetchResult(status="found", lyrics=lyrics, provider=provider_str)

        if status == "instrumental":
            return FetchResult(status="instrumental", lyrics=None, provider=provider_str)

        if status == "not_found":
            try:
                fetched_at = float(data["fetched_at"])
            except (KeyError, TypeError, ValueError):
                self._remove_corrupt(path)
                return None
            age = float(self._now()) - fetched_at
            if age >= self.negative_ttl:
                self._remove_corrupt(path)
                return None
            return FetchResult(status="not_found", lyrics=None, provider=provider_str)

        self._remove_corrupt(path)
        return None

    def put(self, query: TrackQuery, result: FetchResult) -> None:
        """Persist found, instrumental, or not_found results atomically. Errors are never cached."""
        if result.status not in ("found", "instrumental", "not_found"):
            return
        if result.status == "found" and result.lyrics is None:
            return

        self.lyrics_dir.mkdir(parents=True, exist_ok=True)
        target = self._entry_path(query)
        payload = {
            "v": self.SCHEMA_VERSION,
            "query": query.to_dict(),
            "status": result.status,
            "provider": result.provider,
            "lyrics": result.lyrics.to_dict() if result.lyrics is not None else None,
            "fetched_at": float(self._now()),
        }

        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.lyrics_dir,
                prefix=f".{query.cache_key()}.",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_path = Path(fh.name)
                json.dump(payload, fh, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except OSError as exc:
            logger.warning("Failed writing cache entry %s: %s", target, exc)
            if tmp_path is not None:
                self._remove_corrupt(tmp_path)

    def invalidate(self, query: TrackQuery) -> bool:
        """Remove cached entry for query if present; return whether a file was deleted."""
        path = self._entry_path(query)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False
