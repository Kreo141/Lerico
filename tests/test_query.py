from __future__ import annotations

import unittest

from taskbar_lyrics.models import TrackQuery
from taskbar_lyrics.query import (
    build_query,
    clean_title,
    normalize,
    query_variants,
    score_candidate,
    similarity,
)


class TestQuery(unittest.TestCase):
    def test_build_query_list_artist_and_topic(self) -> None:
        q = build_query(["Daft Punk - Topic", "Pharrell Williams"], "Get Lucky", "Random Access Memories", 369_000_000)
        self.assertEqual(q.artist, "Daft Punk - Topic, Pharrell Williams")
        q2 = build_query("Rick Astley - Topic", "Never Gonna Give You Up", "", 213_500_000)
        self.assertEqual(q2.artist, "Rick Astley")
        self.assertAlmostEqual(q2.duration, 213.5)

    def test_build_query_split_empty_artist(self) -> None:
        q = build_query("", "Queen - Bohemian Rhapsody", "", 0)
        self.assertEqual(q.artist, "Queen")
        self.assertEqual(q.title, "Bohemian Rhapsody")
        self.assertEqual(q.duration, 0.0)

    def test_clean_title_and_variants(self) -> None:
        self.assertEqual(clean_title("Never Gonna Give You Up (Official Video)"), "Never Gonna Give You Up")
        self.assertEqual(clean_title("Song [Official Music Video] [4K]"), "Song")
        self.assertEqual(clean_title("Song (Lyric Video) (HD)"), "Song")
        self.assertEqual(clean_title("Bohemian Rhapsody (Remastered 2011)"), "Bohemian Rhapsody")
        self.assertEqual(clean_title("Bohemian Rhapsody - Remastered 2011"), "Bohemian Rhapsody")
        self.assertEqual(clean_title("Get Lucky (feat. Pharrell Williams) (Audio)"), "Get Lucky")
        self.assertEqual(clean_title("Get Lucky feat. Pharrell Williams"), "Get Lucky")
        self.assertEqual(clean_title("Get Lucky ft. Pharrell Williams"), "Get Lucky")

        q_dirty = TrackQuery(artist="Rick Astley", title="Never Gonna Give You Up (Official Video)", duration=213.0)
        variants = query_variants(q_dirty)
        self.assertEqual(len(variants), 2)
        self.assertEqual(variants[0].title, "Never Gonna Give You Up (Official Video)")
        self.assertEqual(variants[1].title, "Never Gonna Give You Up")

        q_clean = TrackQuery(artist="Queen", title="Bohemian Rhapsody", duration=354.0)
        self.assertEqual(len(query_variants(q_clean)), 1)

    def test_normalize_and_similarity(self) -> None:
        self.assertEqual(normalize("Café! — Déjà Vu?"), "cafe deja vu")
        self.assertEqual(similarity("Daft Punk", "Daft Punk, Pharrell Williams"), 1.0)
        self.assertEqual(similarity("", "Queen"), 0.0)
        self.assertEqual(similarity("", ""), 1.0)
        self.assertLess(similarity("Completely Different", "Bohemian Rhapsody"), 0.5)

    def test_score_candidate_thresholds(self) -> None:
        q = TrackQuery(artist="Queen", title="Bohemian Rhapsody", duration=354.0)
        self.assertIsNotNone(score_candidate(q, "Bohemian Rhapsody", "Queen", 355.0))
        # Duration diff > 6s -> None
        self.assertIsNone(score_candidate(q, "Bohemian Rhapsody", "Queen", 361.0))
        # Unknown candidate duration -> still allowed
        self.assertIsNotNone(score_candidate(q, "Bohemian Rhapsody", "Queen", 0.0))
        # Title similarity < 0.6 -> None
        self.assertIsNone(score_candidate(q, "We Will Rock You", "Queen", 354.0))
        # Artist similarity < 0.5 -> None
        self.assertIsNone(score_candidate(q, "Bohemian Rhapsody", "Totally Wrong Band", 354.0))

        # Exact title beats substring match
        s_exact = score_candidate(TrackQuery("Daft Punk", "Get Lucky"), "Get Lucky", "Daft Punk", 0.0)
        s_edit = score_candidate(TrackQuery("Daft Punk", "Get Lucky"), "Get Lucky (Radio Edit)", "Daft Punk", 0.0)
        assert s_exact is not None and s_edit is not None
        self.assertGreater(s_exact, s_edit)


if __name__ == "__main__":
    unittest.main()
