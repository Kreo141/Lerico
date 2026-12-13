#!/usr/bin/env python3
from __future__ import annotations

import time
from typing import List, Tuple

from taskbar_lyrics.models import TrackQuery
from taskbar_lyrics.providers import KugouProvider, LrclibProvider, NeteaseProvider

SONGS: List[TrackQuery] = [
    TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up", duration=214.0),
    TrackQuery(artist="Queen", title="Bohemian Rhapsody", duration=354.0),
    TrackQuery(artist="Daft Punk", title="Get Lucky", duration=369.0),
]


def main() -> int:
    providers = [LrclibProvider(), NeteaseProvider(), KugouProvider()]
    rows: List[Tuple[str, str, str, str, int, int]] = []
    any_failed = False

    for provider in providers:
        for song in SONGS:
            t0 = time.monotonic()
            res = provider.fetch(song, timeout=10.0)
            elapsed_ms = round((time.monotonic() - t0) * 1000)
            word_synced = str(res.lyrics.word_synced) if res.lyrics else "-"
            line_count = len(res.lyrics.lines) if res.lyrics else 0
            if res.status != "found":
                any_failed = True
            rows.append(
                (
                    provider.name,
                    f"{song.artist} - {song.title}",
                    res.status,
                    word_synced,
                    line_count,
                    elapsed_ms,
                )
            )

    headers = ("provider", "song", "status", "word_synced", "lines", "ms")
    widths = [
        max(len(headers[0]), *(len(r[0]) for r in rows)),
        max(len(headers[1]), *(len(r[1]) for r in rows)),
        max(len(headers[2]), *(len(r[2]) for r in rows)),
        max(len(headers[3]), *(len(r[3]) for r in rows)),
        max(len(headers[4]), *(len(str(r[4])) for r in rows)),
        max(len(headers[5]), *(len(str(r[5])) for r in rows)),
    ]

    fmt = (
        f"{{:<{widths[0]}}}  {{:<{widths[1]}}}  {{:<{widths[2]}}}  "
        f"{{:<{widths[3]}}}  {{:>{widths[4]}}}  {{:>{widths[5]}}}"
    )
    print(fmt.format(*headers))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print(fmt.format(r[0], r[1], r[2], r[3], r[4], r[5]))

    return 1 if any_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
