from __future__ import annotations

import time
from typing import Callable, Optional, Tuple


class PlaybackClock:
    """Monotonic playback clock with drift-gated correction and length clamping."""

    DRIFT_THRESHOLD_S = 0.15

    def __init__(self, now: Callable[[], float] = time.monotonic, length: float = 0.0) -> None:
        self._now = now
        self._length = max(0.0, float(length))
        self._anchor_pos = 0.0
        self._anchor_mono = float(self._now())
        self._playing = False
        self._rate = 1.0

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def rate(self) -> float:
        return self._rate

    @property
    def length(self) -> float:
        return self._length

    def set_length(self, length: float) -> None:
        """Update track length (seconds; 0 means unknown/unbounded upper end)."""
        self._length = max(0.0, float(length))
        self._anchor_pos = self._clamp(self._anchor_pos)

    def _clamp(self, pos: float) -> float:
        if pos < 0.0:
            pos = 0.0
        if self._length > 0.0 and pos > self._length:
            pos = self._length
        return pos

    def set(
        self,
        position: float,
        playing: bool,
        rate: float = 1.0,
        length: Optional[float] = None,
    ) -> None:
        """Reset the clock anchor to position at the current monotonic timestamp."""
        if length is not None:
            self._length = max(0.0, float(length))
        mono = float(self._now())
        self._anchor_pos = self._clamp(float(position))
        self._anchor_mono = mono
        self._playing = bool(playing)
        self._rate = float(rate)

    def position(self) -> float:
        """Return interpolated playback position in seconds, clamped to [0, length]."""
        pos = self._anchor_pos
        if self._playing:
            elapsed = float(self._now()) - self._anchor_mono
            if elapsed > 0.0:
                pos += elapsed * self._rate
        return self._clamp(pos)

    def anchor(self) -> Tuple[float, float]:
        """Return (anchor_pos, anchor_monotonic) for client-side interpolation."""
        return (self._anchor_pos, self._anchor_mono)

    def correct(self, sampled_pos: float) -> bool:
        """Adopt sampled_pos only if |drift| > 0.15 s; return whether adopted."""
        sampled = self._clamp(float(sampled_pos))
        current = self.position()
        if abs(sampled - current) > self.DRIFT_THRESHOLD_S:
            self._anchor_pos = sampled
            self._anchor_mono = float(self._now())
            return True
        return False
