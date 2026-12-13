from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re
from typing import Any, Dict, List, Optional


def _norm_key_part(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").casefold().strip())


@dataclass
class Word:
    start: float
    end: float
    text: str  # text keeps trailing space

    def to_dict(self) -> Dict[str, Any]:
        return {"start": self.start, "end": self.end, "text": self.text}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Word":
        return cls(
            start=float(d["start"]),
            end=float(d["end"]),
            text=str(d["text"]),
        )


@dataclass
class Line:
    start: float
    text: str
    end: Optional[float] = None
    words: List[Word] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start": self.start,
            "text": self.text,
            "end": self.end,
            "words": [w.to_dict() for w in self.words],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Line":
        raw_end = d.get("end")
        return cls(
            start=float(d["start"]),
            text=str(d["text"]),
            end=None if raw_end is None else float(raw_end),
            words=[Word.from_dict(w) for w in d.get("words", [])],
        )


@dataclass
class Lyrics:
    lines: List[Line]
    provider: str = ""
    word_synced: bool = False
    instrumental: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "lines": [line.to_dict() for line in self.lines],
            "provider": self.provider,
            "word_synced": self.word_synced,
            "instrumental": self.instrumental,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Lyrics":
        return cls(
            lines=[Line.from_dict(line) for line in d.get("lines", [])],
            provider=str(d.get("provider", "")),
            word_synced=bool(d.get("word_synced", False)),
            instrumental=bool(d.get("instrumental", False)),
        )


@dataclass
class TrackQuery:
    artist: str
    title: str
    album: str = ""
    duration: float = 0.0  # 0 = unknown

    def cache_key(self) -> str:
        raw = (
            f"{_norm_key_part(self.artist)}|"
            f"{_norm_key_part(self.title)}|"
            f"{_norm_key_part(self.album)}|"
            f"{round(self.duration)}"
        )
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artist": self.artist,
            "title": self.title,
            "album": self.album,
            "duration": self.duration,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "TrackQuery":
        return cls(
            artist=str(d.get("artist", "")),
            title=str(d.get("title", "")),
            album=str(d.get("album", "")),
            duration=float(d.get("duration", 0.0)),
        )


@dataclass
class FetchResult:
    status: str  # "found" | "not_found" | "instrumental" | "error"
    lyrics: Optional[Lyrics] = None
    provider: Optional[str] = None
    errors: List[str] = field(default_factory=list)
