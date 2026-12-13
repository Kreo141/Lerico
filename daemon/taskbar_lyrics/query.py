from __future__ import annotations

import difflib
import re
import unicodedata
from typing import List, Optional, Sequence, Union

from .models import TrackQuery

_PAREN_NOISE_RE = re.compile(
    r"""[\(\[]\s*(?:
        official(?:\s+(?:music|lyric))?\s+(?:video|audio|visualizer)
        |lyric\s+video
        |lyrics
        |audio
        |visualizer
        |hd
        |4k
        |remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?
        |\d{4}\s+remaster(?:ed)?(?:\s+version)?
        |(?:feat\.?|ft\.?|featuring)\b[^)\]]*
    )\s*[\)\]]""",
    re.IGNORECASE | re.VERBOSE,
)

_DASH_REMASTER_RE = re.compile(
    r"\s*[-–—]\s*(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?\s*$",
    re.IGNORECASE,
)

_TRAILING_FEAT_RE = re.compile(
    r"\s+(?:feat\.?|ft\.?|featuring)\b.*$",
    re.IGNORECASE,
)

_TOPIC_RE = re.compile(r"\s*-\s*Topic$", re.IGNORECASE)


def build_query(
    artist: Union[str, Sequence[str]],
    title: str,
    album: str = "",
    length_us: float = 0,
) -> TrackQuery:
    """Build a normalized TrackQuery from raw player metadata."""
    if isinstance(artist, (list, tuple)):
        artist_str = ", ".join(str(a).strip() for a in artist if str(a).strip())
    else:
        artist_str = str(artist or "").strip()

    artist_str = _TOPIC_RE.sub("", artist_str).strip()
    title_str = str(title or "").strip()
    album_str = str(album or "").strip()

    if not artist_str and " - " in title_str:
        left, right = title_str.split(" - ", 1)
        artist_str = left.strip()
        title_str = right.strip()

    duration = float(length_us) / 1_000_000.0 if length_us and float(length_us) > 0 else 0.0
    return TrackQuery(
        artist=artist_str,
        title=title_str,
        album=album_str,
        duration=duration,
    )


def clean_title(s: str) -> str:
    """Strip common video/remaster/featuring suffixes from a track title."""
    cleaned = str(s or "").strip()
    # Apply repeatedly in case multiple parenthetical/suffix patterns appear together
    for _ in range(3):
        prev = cleaned
        cleaned = _PAREN_NOISE_RE.sub("", cleaned)
        cleaned = _DASH_REMASTER_RE.sub("", cleaned)
        cleaned = _TRAILING_FEAT_RE.sub("", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned == prev:
            break
    return cleaned


def query_variants(q: TrackQuery) -> List[TrackQuery]:
    """Return the original TrackQuery plus a cleaned-title variant if different."""
    variants = [q]
    cleaned = clean_title(q.title)
    if cleaned and cleaned != q.title:
        variants.append(
            TrackQuery(
                artist=q.artist,
                title=cleaned,
                album=q.album,
                duration=q.duration,
            )
        )
    return variants


def normalize(s: str) -> str:
    """NFKD-normalize, strip combining accents, casefold, and drop punctuation."""
    decomposed = unicodedata.normalize("NFKD", s or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    folded = stripped.casefold()
    no_punct = "".join(
        ch for ch in folded if unicodedata.category(ch)[0] not in ("P", "S")
    )
    return re.sub(r"\s+", " ", no_punct).strip()


def similarity(a: str, b: str) -> float:
    """Return 1.0 if normalized strings contain each other, else difflib ratio."""
    na = normalize(a)
    nb = normalize(b)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def score_candidate(
    q: TrackQuery,
    title: str,
    artist: str,
    duration: float = 0.0,
) -> Optional[float]:
    """Score a search candidate against a TrackQuery, or return None if disqualified."""
    if q.duration > 0 and duration > 0 and abs(q.duration - duration) > 6.0:
        return None

    title_sim = similarity(q.title, title)
    if title_sim < 0.6:
        return None

    if q.artist:
        artist_sim = similarity(q.artist, artist)
        if artist_sim < 0.5:
            return None
    else:
        artist_sim = 0.5

    score = title_sim * 0.6 + artist_sim * 0.4

    # Small tiebreaker preferring closer raw lengths and closer durations
    raw_title_ratio = difflib.SequenceMatcher(None, normalize(q.title), normalize(title)).ratio()
    score -= 0.01 * (1.0 - raw_title_ratio)

    if q.duration > 0 and duration > 0:
        score += 0.05 * max(0.0, 1.0 - abs(q.duration - duration) / 6.0)

    return score
