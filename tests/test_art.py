import colorsys
import hashlib
import io
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.parse

try:
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest(f"Pillow (PIL) not available: {exc}")

from taskbar_lyrics.art import ArtCache, MAX_ART_BYTES, extract_accent_color


def _make_png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (16, 16)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeHeaders(dict):
    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


class _FakeResponse:
    def __init__(self, data: bytes, headers: dict[str, str]) -> None:
        self._stream = io.BytesIO(data)
        self.headers = _FakeHeaders(headers)

    def read(self, n: int = -1) -> bytes:
        return self._stream.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestArtCache(unittest.TestCase):
    def test_empty_and_unsupported_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ArtCache(root=tmp)
            self.assertEqual(cache.resolve(""), ("", ""))
            self.assertEqual(cache.resolve("   "), ("", ""))
            self.assertEqual(cache.resolve("spotify:image:12345"), ("", ""))

    def test_resolve_file_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "cover art.png"
            img_path.write_bytes(_make_png_bytes((35, 165, 200)))

            cache = ArtCache(root=Path(tmp) / "art")
            file_url = f"file://{urllib.parse.quote(str(img_path))}"
            local_path, accent = cache.resolve(file_url)

            self.assertEqual(local_path, str(img_path))
            self.assertRegex(accent, r"^#[0-9a-f]{6}$")

            missing_path, missing_accent = cache.resolve(f"file://{tmp}/missing.png")
            self.assertEqual((missing_path, missing_accent), ("", ""))

    def test_resolve_http_download_and_cache_hit(self) -> None:
        png_bytes = _make_png_bytes((220, 95, 60))
        url = "https://cdn.example.com/album/cover?size=large"
        expected_key = hashlib.sha1(url.encode("utf-8")).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            cache = ArtCache(root=Path(tmp) / "art")

            with mock.patch(
                "urllib.request.urlopen",
                return_value=_FakeResponse(
                    png_bytes,
                    {
                        "Content-Type": "image/png; charset=binary",
                        "Content-Length": str(len(png_bytes)),
                    },
                ),
            ) as mocked_open:
                path1, accent1 = cache.resolve(url)
                path2, accent2 = cache.resolve(url)

            mocked_open.assert_called_once()
            expected_dest = Path(tmp) / "art" / f"{expected_key}.png"
            self.assertEqual(path1, str(expected_dest))
            self.assertEqual(path2, str(expected_dest))
            self.assertRegex(accent1, r"^#[0-9a-f]{6}$")
            self.assertEqual(accent1, accent2)
            self.assertEqual(expected_dest.read_bytes(), png_bytes)

    def test_resolve_http_errors_and_size_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = ArtCache(root=Path(tmp) / "art")

            with mock.patch(
                "urllib.request.urlopen",
                side_effect=urllib.error.URLError("network down"),
            ):
                self.assertEqual(cache.resolve("https://example.com/a.jpg"), ("", ""))

            with mock.patch(
                "urllib.request.urlopen",
                return_value=_FakeResponse(
                    b"small",
                    {
                        "Content-Type": "image/jpeg",
                        "Content-Length": str(MAX_ART_BYTES + 1),
                    },
                ),
            ):
                self.assertEqual(cache.resolve("https://example.com/huge.jpg"), ("", ""))
                self.assertFalse((Path(tmp) / "art").exists())

    def test_extract_accent_color_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            teal_path = Path(tmp) / "teal.png"
            teal_path.write_bytes(_make_png_bytes((24, 175, 185)))
            accent = extract_accent_color(str(teal_path))
            self.assertTrue(re.fullmatch(r"#[0-9a-f]{6}", accent))

            r = int(accent[1:3], 16) / 255.0
            g = int(accent[3:5], 16) / 255.0
            b = int(accent[5:7], 16) / 255.0
            _h, l, s = colorsys.rgb_to_hls(r, g, b)
            self.assertGreaterEqual(l, 0.34)
            self.assertLessEqual(l, 0.63)
            self.assertGreaterEqual(s, 0.34)

            dark_path = Path(tmp) / "dark.png"
            dark_path.write_bytes(_make_png_bytes((5, 5, 5)))
            dark_accent = extract_accent_color(str(dark_path))
            self.assertRegex(dark_accent, r"^#[0-9a-f]{6}$")

            self.assertEqual(extract_accent_color(str(Path(tmp) / "nope.png")), "")


if __name__ == "__main__":
    unittest.main()
