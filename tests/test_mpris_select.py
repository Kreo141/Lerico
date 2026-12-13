import unittest

from taskbar_lyrics.mpris import (
    PlayerInfo,
    is_ignored_player,
    parse_metadata,
    select_active,
)


class TestMprisSelect(unittest.TestCase):
    def test_select_active_empty_and_stopped(self) -> None:
        self.assertIsNone(select_active([]))
        stopped = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.vlc",
            unique=":1.1",
            short_name="vlc",
            status="Stopped",
            last_change_ts=100.0,
        )
        self.assertIsNone(select_active([stopped]))

    def test_select_active_prefers_most_recent_playing(self) -> None:
        p1 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.spotify",
            unique=":1.1",
            short_name="spotify",
            status="Playing",
            last_playing_ts=10.0,
            last_change_ts=10.0,
        )
        p2 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.mpv",
            unique=":1.2",
            short_name="mpv",
            status="Playing",
            last_playing_ts=20.0,
            last_change_ts=20.0,
        )
        p3 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.vlc",
            unique=":1.3",
            short_name="vlc",
            status="Paused",
            last_playing_ts=5.0,
            last_change_ts=50.0,
        )
        chosen = select_active([p1, p2, p3])
        self.assertIs(chosen, p2)

    def test_select_active_falls_back_to_most_recent_paused(self) -> None:
        p1 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.spotify",
            unique=":1.1",
            short_name="spotify",
            status="Paused",
            last_playing_ts=30.0,
            last_change_ts=40.0,
        )
        p2 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.vlc",
            unique=":1.2",
            short_name="vlc",
            status="Paused",
            last_playing_ts=10.0,
            last_change_ts=55.0,
        )
        p3 = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.mpv",
            unique=":1.3",
            short_name="mpv",
            status="Stopped",
            last_change_ts=99.0,
        )
        chosen = select_active([p1, p2, p3])
        self.assertIs(chosen, p2)

    def test_ignored_players(self) -> None:
        self.assertTrue(
            is_ignored_player("org.mpris.MediaPlayer2.playerctld", ["playerctld"])
        )
        self.assertTrue(
            is_ignored_player(
                "org.mpris.MediaPlayer2.playerctld.instance42", ["playerctld"]
            )
        )
        self.assertFalse(
            is_ignored_player("org.mpris.MediaPlayer2.spotify", ["playerctld"])
        )

    def test_parse_metadata(self) -> None:
        meta = parse_metadata(
            {
                "mpris:trackid": "/org/mpris/Track/7",
                "mpris:length": 213500000,
                "xesam:artist": ["Artist One", "Artist Two"],
                "xesam:title": "Song Title",
                "xesam:album": "Album Name",
                "xesam:url": "file:///music/song.flac",
            }
        )
        self.assertEqual(meta.trackid, "/org/mpris/Track/7")
        self.assertEqual(meta.artist, "Artist One, Artist Two")
        self.assertEqual(meta.title, "Song Title")
        self.assertEqual(meta.album, "Album Name")
        self.assertEqual(meta.length_us, 213500000)
        self.assertAlmostEqual(meta.length_s, 213.5)
        self.assertEqual(meta.url, "file:///music/song.flac")


if __name__ == "__main__":
    unittest.main()
