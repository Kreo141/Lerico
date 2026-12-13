from __future__ import annotations

from bisect import bisect_right
from typing import Any, Dict, List, Optional

from .models import Line, Lyrics, TrackQuery


def clamp(val: float, lo: float, hi: float) -> float:
    """Clamp val to the inclusive range [lo, hi]."""
    return max(lo, min(hi, val))


def effective_end(line: Line, next_start: Optional[float]) -> float:
    """Compute effective end timestamp for a lyric line, capping long instrumental gaps."""
    start = line.start
    if line.end is not None:
        end = line.end
    elif next_start is not None:
        end = next_start
    else:
        end = start + 5.0

    if end - start > 10.0:
        end = start + clamp(0.07 * len(line.text) + 1.5, 2.0, 10.0)

    if end <= start:
        end = start + 0.5

    return end


def sung_chars(
    line: Line,
    pos: float,
    next_start: Optional[float] = None,
    end: Optional[float] = None,
) -> float:
    """Compute sung character count (float, in Unicode code points) at playback position pos."""
    if line.words:
        total = 0.0
        for word in line.words:
            wlen = len(word.text)
            if pos >= word.end:
                total += wlen
            elif pos > word.start:
                span = word.end - word.start
                if span > 0.0:
                    total += wlen * clamp((pos - word.start) / span, 0.0, 1.0)
        return total

    eff_end = effective_end(line, next_start) if end is None else end
    span = eff_end - line.start
    if span <= 0.0:
        return float(len(line.text)) if pos >= line.start else 0.0
    ratio = clamp((pos - line.start) / span, 0.0, 1.0)
    return len(line.text) * ratio


def line_progress(
    line: Line,
    pos: float,
    next_start: Optional[float] = None,
    end: Optional[float] = None,
) -> float:
    """Compute normalized line progress in [0.0, 1.0]."""
    sc = sung_chars(line, pos, next_start=next_start, end=end)
    return sc / max(1, len(line.text))


def find_line_index(lyrics: Optional[Lyrics], pos: float) -> int:
    """Find active line index at pos via bisect_right on line starts, minus 1 (-1 before first line)."""
    if lyrics is None or not lyrics.lines:
        return -1
    starts = [line.start for line in lyrics.lines]
    return bisect_right(starts, pos) - 1


def build_state(
    *,
    seq: int,
    status: str,
    player: str,
    track: Optional[TrackQuery],
    lyrics_status: str,
    provider: str,
    lyrics: Optional[Lyrics],
    anchor_pos: float,
    anchor_monotonic: float,
    current_pos: float,
    rate: float,
    offset_ms: float = 0.0,
    art_path: str = "",
    accent_color: str = "",
) -> Dict[str, Any]:
    """Build the IPC state dictionary matching docs/PROTOCOL.md."""
    offset_s = float(offset_ms) / 1000.0
    effective_anchor_pos = float(anchor_pos) + offset_s
    effective_current_pos = float(current_pos) + offset_s

    if track is not None:
        track_dict = {
            "artist": track.artist,
            "title": track.title,
            "album": track.album,
            "length": float(track.duration),
            "art_path": art_path,
            "accent_color": accent_color,
        }
    else:
        track_dict = {
            "artist": "",
            "title": "",
            "album": "",
            "length": 0.0,
            "art_path": art_path,
            "accent_color": accent_color,
        }

    lines_list: List[Dict[str, Any]] = []
    if lyrics_status == "found" and lyrics is not None and lyrics.lines:
        line_count = len(lyrics.lines)
        for idx, ln in enumerate(lyrics.lines):
            nxt = lyrics.lines[idx + 1].start if idx + 1 < line_count else None
            lines_list.append(
                {
                    "index": idx,
                    "start": ln.start,
                    "end": effective_end(ln, nxt),
                    "text": ln.text,
                    "words": [[w.start, w.end, w.text] for w in ln.words],
                }
            )
        line_index = find_line_index(lyrics, effective_current_pos)
        word_synced = bool(lyrics.word_synced)
        if 0 <= line_index < line_count:
            cur = lyrics.lines[line_index]
            next_start = (
                lyrics.lines[line_index + 1].start if line_index + 1 < line_count else None
            )
            eff_end = effective_end(cur, next_start)
            line_dict: Optional[Dict[str, Any]] = {
                "text": cur.text,
                "start": cur.start,
                "end": eff_end,
                "words": [[w.start, w.end, w.text] for w in cur.words],
            }
            progress = line_progress(cur, effective_current_pos, end=eff_end)
        else:
            line_dict = None
            progress = 0.0

        next_idx = line_index + 1
        next_line = lyrics.lines[next_idx].text if 0 <= next_idx < line_count else None
    else:
        line_count = len(lyrics.lines) if (lyrics_status == "found" and lyrics is not None) else 0
        line_index = -1
        word_synced = bool(lyrics.word_synced) if (lyrics_status == "found" and lyrics is not None) else False
        line_dict = None
        next_line = None
        progress = 0.0

    return {
        "version": 1,
        "seq": int(seq),
        "status": status,
        "player": player,
        "track": track_dict,
        "art_path": art_path,
        "accent_color": accent_color,
        "lyrics_status": lyrics_status,
        "provider": provider,
        "word_synced": word_synced,
        "line_index": line_index,
        "line_count": line_count,
        "line": line_dict,
        "lines": lines_list,
        "next_line": next_line,
        "position": effective_anchor_pos,
        "anchor_monotonic": float(anchor_monotonic),
        "rate": float(rate),
        "progress": float(progress),
        "offset": offset_s,
    }
