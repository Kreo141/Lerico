import json
import math
import unittest

from taskbar_lyrics.clock import PlaybackClock


class TestPlaybackClock(unittest.TestCase):
    def test_initial_state(self) -> None:
        now = [100.0]
        clock = PlaybackClock(now=lambda: now[0])
        self.assertEqual(clock.position(), 0.0)
        self.assertEqual(clock.anchor(), (0.0, 100.0))

    def test_playing_advances_with_rate(self) -> None:
        now = [10.0]
        clock = PlaybackClock(now=lambda: now[0])
        clock.set(5.0, playing=True, rate=1.5)
        now[0] = 14.0
        self.assertAlmostEqual(clock.position(), 11.0, places=6)

        # Pausing freezes the position
        clock.set(clock.position(), playing=False, rate=1.5)
        now[0] = 20.0
        self.assertAlmostEqual(clock.position(), 11.0, places=6)

    def test_length_clamping(self) -> None:
        now = [0.0]
        clock = PlaybackClock(now=lambda: now[0], length=30.0)
        clock.set(-5.0, playing=False)
        self.assertEqual(clock.position(), 0.0)

        clock.set(25.0, playing=True, rate=1.0)
        now[0] = 10.0
        self.assertEqual(clock.position(), 30.0)

    def test_correct_drift_threshold(self) -> None:
        now = [50.0]
        clock = PlaybackClock(now=lambda: now[0], length=200.0)
        clock.set(10.0, playing=True, rate=1.0)

        now[0] = 52.0  # clock expects 12.0
        self.assertFalse(clock.correct(12.14))
        self.assertEqual(clock.anchor(), (10.0, 50.0))

        now[0] = 54.0  # clock expects 14.0
        self.assertTrue(clock.correct(14.5))
        self.assertEqual(clock.anchor(), (14.5, 54.0))
        self.assertAlmostEqual(clock.position(), 14.5, places=6)

    def test_non_finite_inputs_sanitized(self) -> None:
        now = [10.0]
        clock = PlaybackClock(now=lambda: now[0], length=float("nan"))
        self.assertEqual(clock.length, 0.0)

        clock.set(12.0, playing=True, rate=1.5, length=100.0)
        clock.set(float("nan"), playing=True, rate=float("nan"), length=float("inf"))
        self.assertEqual(clock.length, 0.0)
        self.assertEqual(clock.rate, 1.0)
        self.assertTrue(math.isfinite(clock.position()))
        self.assertAlmostEqual(clock.position(), 12.0, places=6)

        clock.set(float("inf"), playing=False, rate=float("-inf"))
        self.assertEqual(clock.rate, 1.0)
        self.assertTrue(math.isfinite(clock.position()))
        self.assertAlmostEqual(clock.position(), 12.0, places=6)

        anchor_pos, anchor_mono = clock.anchor()
        serialized = json.dumps(
            {"pos": clock.position(), "anchor_pos": anchor_pos, "anchor_mono": anchor_mono, "rate": clock.rate},
            allow_nan=False,
        )
        self.assertIn('"pos": 12.0', serialized)

        self.assertFalse(clock.correct(float("nan")))
        self.assertFalse(clock.correct(float("inf")))
        self.assertAlmostEqual(clock.position(), 12.0, places=6)


if __name__ == "__main__":
    unittest.main()
