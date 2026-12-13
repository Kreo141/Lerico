from __future__ import annotations

import colorsys
import hashlib
import logging
import os
from pathlib import Path
import tempfile
from typing import Optional, Tuple, Union
import urllib.error
import urllib.parse
import urllib.request

try:
    from PIL import Image
except ImportError:  # pragma: no cover - optional runtime dependency
    Image = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

DEFAULT_ART_CACHE_ROOT = Path.home() / ".cache" / "taskbar-lyrics" / "art"
MAX_ART_BYTES = 10 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024

_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def extract_accent_color(image_path: str) -> str:
    """Extract a dark-mode friendly ambient accent hex color (#rrggbb) from an image."""
    if Image is None or not image_path:
        return ""

    try:
        with Image.open(image_path) as img:
            rgb = img.convert("RGB").resize((32, 32))
            pixels = list(rgb.getdata())
    except Exception as exc:
        logger.debug("Failed to extract accent color from %s: %s", image_path, exc)
        return ""

    if not pixels:
        return ""

    vibrant = []
    for r, g, b in pixels:
        _h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if v < 0.15 or v > 0.92 or s < 0.18:
            continue
        vibrant.append((r, g, b))

    chosen = vibrant if vibrant else pixels
    count = float(len(chosen))
    avg_r = sum(p[0] for p in chosen) / (count * 255.0)
    avg_g = sum(p[1] for p in chosen) / (count * 255.0)
    avg_b = sum(p[2] for p in chosen) / (count * 255.0)

    h, l, s = colorsys.rgb_to_hls(avg_r, avg_g, avg_b)
    l = max(0.35, min(0.62, l))
    if s > 0.08:
        s = max(0.35, s)

    nr, ng, nb = colorsys.hls_to_rgb(h, l, s)
    ri = max(0, min(255, int(round(nr * 255.0))))
    gi = max(0, min(255, int(round(ng * 255.0))))
    bi = max(0, min(255, int(round(nb * 255.0))))
    return f"#{ri:02x}{gi:02x}{bi:02x}"


def _pick_extension(content_type: str, url: str) -> str:
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype in _CONTENT_TYPE_EXT:
        return _CONTENT_TYPE_EXT[ctype]

    parsed = urllib.parse.urlparse(url)
    suffix = Path(urllib.parse.unquote(parsed.path)).suffix.lower()
    if suffix and len(suffix) <= 6 and suffix[1:].isalnum():
        return suffix
    return ".img"


class ArtCache:
    """Disk cache for album artwork resolved from file:// or http(s):// URLs."""

    def __init__(self, root: Union[Path, str] = DEFAULT_ART_CACHE_ROOT) -> None:
        self.root = Path(root).expanduser()

    def _find_cached(self, key: str) -> Optional[Path]:
        if not self.root.is_dir():
            return None
        try:
            for candidate in sorted(self.root.glob(f"{key}.*")):
                if candidate.suffix == ".tmp":
                    continue
                try:
                    if candidate.is_file() and candidate.stat().st_size > 0:
                        return candidate
                except OSError:
                    continue
        except OSError:
            return None
        return None

    def resolve(self, art_url: str, timeout: float = 6.0) -> Tuple[str, str]:
        """Resolve art_url to (local_path, accent_hex), downloading and caching HTTP(S) art."""
        url = (art_url or "").strip()
        if not url:
            return ("", "")

        if url.startswith("file://"):
            return self._resolve_file(url)

        if url.startswith(("http://", "https://")):
            return self._resolve_http(url, timeout=timeout)

        return ("", "")

    def _resolve_file(self, url: str) -> Tuple[str, str]:
        parsed = urllib.parse.urlparse(url)
        if parsed.netloc and parsed.netloc != "localhost":
            return ("", "")
        raw_path = urllib.parse.unquote(parsed.path)
        if not raw_path:
            return ("", "")
        path = Path(raw_path)
        try:
            if not path.is_file():
                return ("", "")
        except OSError:
            return ("", "")
        local_path = str(path)
        return (local_path, extract_accent_color(local_path))

    def _resolve_http(self, url: str, timeout: float) -> Tuple[str, str]:
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()
        cached = self._find_cached(key)
        if cached is not None:
            local_path = str(cached)
            return (local_path, extract_accent_color(local_path))

        req = urllib.request.Request(url, headers={"User-Agent": "taskbar-lyrics/1.0"})
        tmp_path: Optional[Path] = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_len = resp.headers.get("Content-Length") if resp.headers else None
                if raw_len is not None:
                    try:
                        if int(raw_len) > MAX_ART_BYTES:
                            logger.warning("Art too large (%s bytes): %s", raw_len, url)
                            return ("", "")
                    except ValueError:
                        pass

                content_type = resp.headers.get("Content-Type", "") if resp.headers else ""
                ext = _pick_extension(content_type, url)
                dest = self.root / f"{key}{ext}"

                self.root.mkdir(parents=True, exist_ok=True)
                total = 0
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=self.root,
                    prefix=f".{key}.",
                    suffix=".tmp",
                    delete=False,
                ) as fh:
                    tmp_path = Path(fh.name)
                    while True:
                        chunk = resp.read(_READ_CHUNK_BYTES)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_ART_BYTES:
                            logger.warning("Art exceeded %d bytes: %s", MAX_ART_BYTES, url)
                            fh.close()
                            self._unlink_quiet(tmp_path)
                            return ("", "")
                        fh.write(chunk)
                    fh.flush()
                    os.fsync(fh.fileno())

                if total == 0:
                    self._unlink_quiet(tmp_path)
                    return ("", "")

                os.replace(tmp_path, dest)
                tmp_path = None
                local_path = str(dest)
                return (local_path, extract_accent_color(local_path))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            logger.warning("Failed to fetch art %s: %s", url, exc)
            return ("", "")
        finally:
            if tmp_path is not None:
                self._unlink_quiet(tmp_path)

    @staticmethod
    def _unlink_quiet(path: Path) -> None:
        try:
            path.unlink()
        except OSError:
            pass
