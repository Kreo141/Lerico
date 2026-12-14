from __future__ import annotations

import base64
import math
import re
import zlib
from typing import List, Optional, Tuple, Union

try:
    import yaml
except ImportError:  # pragma: no cover - optional dependency fallback
    yaml = None  # type: ignore[assignment]

from .models import Line, Lyrics, Word
from .query import normalize, similarity

_LRC_OFFSET_RE = re.compile(r"^\s*\[offset\s*:\s*([+-]?\d+)\s*\]\s*$", re.IGNORECASE)
_LRC_STAMP_RE = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d+))?\]")
_A2_WORD_STAMP_RE = re.compile(r"<(\d+):(\d{1,2})(?:[.:](\d+))?>")
_YRC_LINE_RE = re.compile(r"^\[(\d+),(\d+)\](.*)$")
_YRC_WORD_RE = re.compile(r"\((\d+),(\d+)(?:,\d+)?\)")
_KRC_LINE_RE = re.compile(r"^\[(\d+),(\d+)\](.*)$")
_KRC_WORD_RE = re.compile(r"<(\d+),(\d+)(?:,\d+)?>")

_KRC_KEY = bytes([0x40, 0x47, 0x61, 0x77, 0x5E, 0x32, 0x74, 0x47, 0x51, 0x36, 0x31, 0x2D, 0xCE, 0xD2, 0x6E, 0x69])

_CREDIT_LINE_RE = re.compile(
    r"^\s*(作词|作曲|编曲|制作人|混音|母带|和声|录音|监制|出品|"
    r"Lyrics by|Composed by|Produced by|Arranged by|Written by)\s*[:：]",
    re.IGNORECASE,
)
_PAREN_STRIP_RE = re.compile(r"[\(\[（][^)\]）]*[\)\]）]")
_DASH_SPLIT_RE = re.compile(r"\s+[-–—]\s+")


def _stamp_to_seconds(minutes: str, seconds: str, frac: Optional[str]) -> float:
    base = int(minutes) * 60 + int(seconds)
    if frac:
        base += float(f"0.{frac}")
    return float(base)


def _compute_word_synced(lines: List[Line]) -> bool:
    non_empty = [line for line in lines if line.text.strip()]
    if not non_empty:
        return False
    with_words = sum(1 for line in non_empty if line.words)
    return with_words * 2 >= len(non_empty)


def _finalize_line_words(words: List[Word]) -> Tuple[str, List[Word]]:
    """Strip trailing whitespace across words so line.text == ''.join(w.text for w in words)."""
    while words:
        cleaned = words[-1].text.replace("\r", "").rstrip()
        if cleaned:
            words[-1] = Word(start=words[-1].start, end=words[-1].end, text=cleaned)
            break
        words.pop()
    text = "".join(w.text for w in words)
    return text, words


def _parse_a2_words(body: str, line_start: float, offset_sec: float) -> Tuple[List[Word], Optional[float], bool]:
    """Parse enhanced A2 <mm:ss.xx> word stamps from a single line body."""
    matches = list(_A2_WORD_STAMP_RE.finditer(body))
    if not matches:
        return [], None, False

    raw_segments: List[Tuple[float, str]] = []
    leading = body[: matches[0].start()].replace("\r", "")
    if leading.strip():
        raw_segments.append((line_start, leading))

    trailing_stamp: Optional[float] = None
    for idx, match in enumerate(matches):
        stamp = max(0.0, _stamp_to_seconds(match.group(1), match.group(2), match.group(3)) - offset_sec)
        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        seg = body[match.end() : next_start].replace("\r", "")
        if idx == len(matches) - 1 and not seg.strip():
            trailing_stamp = stamp
        else:
            raw_segments.append((stamp, seg))

    words: List[Word] = []
    for idx, (w_start, seg) in enumerate(raw_segments):
        if idx + 1 < len(raw_segments):
            w_end = raw_segments[idx + 1][0]
        elif trailing_stamp is not None:
            w_end = trailing_stamp
        else:
            w_end = w_start
        if w_end < w_start:
            w_end = w_start
        words.append(Word(start=w_start, end=w_end, text=seg))

    return words, trailing_stamp, trailing_stamp is None


def parse_lrc(text: str, provider: str = "") -> Lyrics:
    """Parse standard or enhanced A2 LRC text into a Lyrics object."""
    if not text:
        return Lyrics(lines=[], provider=provider, word_synced=False)
    text = text.lstrip("\ufeff")

    raw_lines = text.splitlines()
    offset_ms = 0
    for raw in raw_lines:
        m = _LRC_OFFSET_RE.match(raw.replace("\r", ""))
        if m:
            offset_ms = int(m.group(1))
    offset_sec = offset_ms / 1000.0

    # Track entries along with whether the last word still needs next-line end resolution
    parsed: List[Tuple[Line, bool]] = []

    for raw in raw_lines:
        cleaned_raw = raw.replace("\r", "")
        if _LRC_OFFSET_RE.match(cleaned_raw):
            continue

        # Collect leading consecutive [mm:ss...] timestamps
        pos = 0
        stamps: List[float] = []
        while pos < len(cleaned_raw):
            if cleaned_raw[pos] == " " or cleaned_raw[pos] == "\t":
                if not stamps:
                    pos += 1
                    continue
                break
            m = _LRC_STAMP_RE.match(cleaned_raw, pos)
            if not m:
                break
            stamps.append(max(0.0, _stamp_to_seconds(m.group(1), m.group(2), m.group(3)) - offset_sec))
            pos = m.end()

        if not stamps:
            continue

        body = cleaned_raw[pos:]
        if len(stamps) == 1 and _A2_WORD_STAMP_RE.search(body):
            words, trailing_stamp, needs_next_end = _parse_a2_words(body, stamps[0], offset_sec)
            line_text, words = _finalize_line_words(words)
            if not words:
                needs_next_end = False
            line_end = trailing_stamp if trailing_stamp is not None and trailing_stamp >= stamps[0] else None
            parsed.append((Line(start=stamps[0], text=line_text, end=line_end, words=words), needs_next_end))
        else:
            plain = _A2_WORD_STAMP_RE.sub("", body).strip() if _A2_WORD_STAMP_RE.search(body) else body.strip()
            for ts in stamps:
                parsed.append((Line(start=ts, text=plain, end=None, words=[]), False))

    parsed.sort(key=lambda pair: pair[0].start)

    lines: List[Line] = [pair[0] for pair in parsed]
    for idx, (line, needs_next_end) in enumerate(parsed):
        if needs_next_end and line.words:
            last = line.words[-1]
            next_start = lines[idx + 1].start if idx + 1 < len(lines) else None
            if next_start is not None and next_start > last.start:
                last.end = next_start
            else:
                last.end = last.start + 1.0

    return Lyrics(
        lines=lines,
        provider=provider,
        word_synced=_compute_word_synced(lines),
    )


def _recover_yaml_bool_word(raw_val: object, line_text: str, cursor: int) -> str:
    """Recover original YAML 1.1 boolean-coerced words like 'on'/'no'/'yes' from line_text."""
    if not isinstance(raw_val, bool):
        return str(raw_val)

    candidates = ("on", "yes", "true", "y") if raw_val else ("off", "no", "false", "n")
    tail = line_text[cursor:]
    for cand in candidates:
        m = re.match(rf"{cand}\b\s*", tail, re.IGNORECASE)
        if m:
            return m.group(0)
    return "on" if raw_val else "no"


def _finite_ms_to_s(raw: object) -> float:
    val = float(raw) / 1000.0  # type: ignore[arg-type]
    if not math.isfinite(val):
        raise ValueError("non-finite timestamp")
    return val


def parse_lyricsfile(yaml_text: str, provider: str = "lrclib") -> Optional[Lyrics]:
    """Parse LRCLIB YAML lyricsfile format into Lyrics, or None if unavailable/malformed."""
    if yaml is None or not yaml_text or not isinstance(yaml_text, str):
        return None

    try:
        doc = yaml.safe_load(yaml_text)
    except Exception:
        return None

    if not isinstance(doc, dict):
        return None

    meta = doc.get("metadata")
    if meta is not None and not isinstance(meta, dict):
        return None
    instrumental = bool(meta.get("instrumental", False)) if isinstance(meta, dict) else False

    raw_lines = doc.get("lines")
    if raw_lines is None:
        if instrumental:
            return Lyrics(lines=[], provider=provider, word_synced=False, instrumental=True)
        return None
    if not isinstance(raw_lines, list):
        return None

    parsed_lines: List[Line] = []
    for item in raw_lines:
        if not isinstance(item, dict) or "start_ms" not in item:
            return None
        try:
            start = max(0.0, _finite_ms_to_s(item["start_ms"]))
        except (TypeError, ValueError):
            return None

        raw_end = item.get("end_ms")
        end: Optional[float] = None
        if raw_end is not None:
            try:
                end = max(start, _finite_ms_to_s(raw_end))
            except (TypeError, ValueError):
                return None

        raw_line_text = item.get("text")
        if raw_line_text is None:
            line_text = ""
        elif isinstance(raw_line_text, bool):
            line_text = "On" if raw_line_text else "No"
        else:
            line_text = str(raw_line_text).replace("\r", "").rstrip()

        raw_words = item.get("words")
        words: List[Word] = []
        if isinstance(raw_words, list) and raw_words:
            cursor = 0
            for w_item in raw_words:
                if not isinstance(w_item, dict) or "start_ms" not in w_item:
                    return None
                try:
                    w_start = max(0.0, _finite_ms_to_s(w_item["start_ms"]))
                except (TypeError, ValueError):
                    return None
                w_end_raw = w_item.get("end_ms")
                if w_end_raw is not None:
                    try:
                        w_end = max(w_start, _finite_ms_to_s(w_end_raw))
                    except (TypeError, ValueError):
                        return None
                else:
                    w_end = w_start

                raw_wt = w_item.get("text")
                if raw_wt is None:
                    w_text = ""
                elif isinstance(raw_wt, bool):
                    w_text = _recover_yaml_bool_word(raw_wt, line_text, cursor)
                else:
                    w_text = str(raw_wt).replace("\r", "")

                cursor += len(w_text)
                if w_text:
                    words.append(Word(start=w_start, end=w_end, text=w_text))

            # Fill missing word ends from next word start
            for i in range(len(words)):
                if words[i].end <= words[i].start:
                    if i + 1 < len(words):
                        words[i].end = max(words[i].start, words[i + 1].start)
                    elif end is not None and end > words[i].start:
                        words[i].end = end

            joined_text, words = _finalize_line_words(words)
            if words:
                line_text = joined_text

        parsed_lines.append(Line(start=start, text=line_text, end=end, words=words))

    parsed_lines.sort(key=lambda ln: ln.start)

    # Resolve last word's end if still unset against next line's start
    for idx, line in enumerate(parsed_lines):
        if line.words and line.words[-1].end <= line.words[-1].start:
            last = line.words[-1]
            next_start = parsed_lines[idx + 1].start if idx + 1 < len(parsed_lines) else None
            if next_start is not None and next_start > last.start:
                last.end = next_start
            else:
                last.end = last.start + 1.0

    return Lyrics(
        lines=parsed_lines,
        provider=provider,
        word_synced=_compute_word_synced(parsed_lines),
        instrumental=instrumental,
    )


def _parse_timed_word_format(
    text: str,
    line_re: re.Pattern[str],
    word_re: re.Pattern[str],
    relative_words: bool,
    provider: str,
) -> Lyrics:
    """Shared parser for YRC (absolute ms words) and KRC (relative ms words)."""
    if not text:
        return Lyrics(lines=[], provider=provider, word_synced=False)
    text = text.lstrip("\ufeff")

    raw_lines = text.splitlines()
    offset_ms = 0
    for raw in raw_lines:
        m = _LRC_OFFSET_RE.match(raw.replace("\r", ""))
        if m:
            offset_ms = int(m.group(1))
    offset_sec = offset_ms / 1000.0

    lines: List[Line] = []
    for raw in raw_lines:
        cleaned = raw.replace("\r", "").strip()
        m = line_re.match(cleaned)
        if not m:
            continue

        line_start_ms = int(m.group(1))
        line_dur_ms = int(m.group(2))
        body = m.group(3)

        line_start = max(0.0, line_start_ms / 1000.0 - offset_sec)
        line_end = max(line_start, (line_start_ms + line_dur_ms) / 1000.0 - offset_sec) if line_dur_ms > 0 else None

        word_matches = list(word_re.finditer(body))
        words: List[Word] = []
        if word_matches:
            for idx, wm in enumerate(word_matches):
                w_ms = int(wm.group(1))
                w_dur_ms = int(wm.group(2))
                base_ms = line_start_ms if relative_words else 0
                w_start = max(0.0, (base_ms + w_ms) / 1000.0 - offset_sec)
                w_end = max(w_start, (base_ms + w_ms + w_dur_ms) / 1000.0 - offset_sec)
                next_pos = word_matches[idx + 1].start() if idx + 1 < len(word_matches) else len(body)
                w_text = body[wm.end() : next_pos].replace("\r", "")
                if w_text:
                    words.append(Word(start=w_start, end=w_end, text=w_text))

            line_text, words = _finalize_line_words(words)
        else:
            line_text = body.strip()

        lines.append(Line(start=line_start, text=line_text, end=line_end, words=words))

    lines.sort(key=lambda ln: ln.start)
    return Lyrics(
        lines=lines,
        provider=provider,
        word_synced=_compute_word_synced(lines),
    )


def parse_yrc(text: str, provider: str = "netease") -> Lyrics:
    """Parse NetEase YRC word-synced lyrics."""
    return _parse_timed_word_format(
        text=text,
        line_re=_YRC_LINE_RE,
        word_re=_YRC_WORD_RE,
        relative_words=False,
        provider=provider,
    )


def decode_krc(b64_content: Union[str, bytes]) -> str:
    """Decode base64 + XOR + zlib Kugou KRC content into UTF-8 text."""
    raw = base64.b64decode(b64_content)
    if len(raw) < 4 or raw[:4] != b"krc1":
        raise ValueError("Invalid KRC header (expected krc1)")
    encrypted = raw[4:]
    decrypted = bytes(byte ^ _KRC_KEY[idx % 16] for idx, byte in enumerate(encrypted))
    plain_bytes = zlib.decompress(decrypted)
    text = plain_bytes.decode("utf-8", errors="replace")
    return text.lstrip("\ufeff")


def parse_krc(text: str, provider: str = "kugou") -> Lyrics:
    """Parse decoded Kugou KRC word-synced lyrics (word offsets relative to line start)."""
    return _parse_timed_word_format(
        text=text,
        line_re=_KRC_LINE_RE,
        word_re=_KRC_WORD_RE,
        relative_words=True,
        provider=provider,
    )


def _strip_parens(s: str) -> str:
    return re.sub(r"\s+", " ", _PAREN_STRIP_RE.sub("", s or "")).strip()


def _side_matches(part: str, expected: str) -> bool:
    if not part or not expected:
        return False
    p_clean = _strip_parens(part)
    e_clean = _strip_parens(expected)
    if similarity(part, expected) >= 0.75:
        return True
    if p_clean and e_clean and similarity(p_clean, e_clean) >= 0.75:
        return True
    return False


def _is_title_artist_banner(line_text: str, title: str, artist: str) -> bool:
    if not line_text or not title or not artist:
        return False
    for m in _DASH_SPLIT_RE.finditer(line_text):
        left = line_text[: m.start()].strip()
        right = line_text[m.end() :].strip()
        if (_side_matches(left, title) and _side_matches(right, artist)) or (
            _side_matches(left, artist) and _side_matches(right, title)
        ):
            return True
    # Also accept exact normalized concatenation when spaces around '-' differ
    norm_line = normalize(line_text)
    norm_t = normalize(title)
    norm_a = normalize(artist)
    if norm_t and norm_a and norm_line in (f"{norm_t} {norm_a}", f"{norm_a} {norm_t}"):
        return True
    return False


def filter_credits(lyrics: Lyrics, title: str = "", artist: str = "") -> Lyrics:
    """Remove credit lines and a leading 'Title - Artist' banner, updating word_synced."""
    kept: List[Line] = []
    checked_first_nonempty = False

    for line in lyrics.lines:
        stripped = line.text.strip()
        if not checked_first_nonempty and stripped:
            checked_first_nonempty = True
            if _is_title_artist_banner(stripped, title, artist):
                continue

        if _CREDIT_LINE_RE.match(line.text):
            continue

        kept.append(line)

    lyrics.lines = kept
    lyrics.word_synced = _compute_word_synced(kept)
    return lyrics
