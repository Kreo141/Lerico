import unittest
from unittest import mock

try:
    import dbus
    from taskbar_lyrics.mpris import (
        MPRIS_PATH,
        MPRIS_PLAYER_IFACE,
        MprisWatcher,
        PlayerInfo,
        TrackMetadata,
        is_ignored_player,
        parse_metadata,
        select_active,
    )
except ImportError as exc:
    raise unittest.SkipTest(f"dbus-python not available: {exc}")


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
                "mpris:artUrl": "  https://example.com/cover.jpg  ",
            }
        )
        self.assertEqual(meta.trackid, "/org/mpris/Track/7")
        self.assertEqual(meta.artist, "Artist One, Artist Two")
        self.assertEqual(meta.title, "Song Title")
        self.assertEqual(meta.album, "Album Name")
        self.assertEqual(meta.length_us, 213500000)
        self.assertAlmostEqual(meta.length_s, 213.5)
        self.assertEqual(meta.url, "file:///music/song.flac")
        self.assertEqual(meta.art_url, "https://example.com/cover.jpg")
        self.assertEqual(parse_metadata({}).art_url, "")

    def test_set_position(self) -> None:
        mock_bus = mock.MagicMock()
        mock_obj = mock.MagicMock()
        mock_iface = mock.MagicMock()
        mock_bus.get_object.return_value = mock_obj

        watcher = MprisWatcher(bus=mock_bus)
        no_trackid = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.spotify",
            unique=":1.1",
            short_name="spotify",
            metadata=TrackMetadata(trackid=""),
        )
        self.assertFalse(watcher.set_position(no_trackid, 5_000_000))

        player = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.spotify",
            unique=":1.1",
            short_name="spotify",
            metadata=TrackMetadata(trackid="/org/mpris/Track/7"),
        )
        with mock.patch("dbus.Interface", return_value=mock_iface) as iface_cls:
            self.assertTrue(watcher.set_position(player, -250))
            mock_bus.get_object.assert_called_with(
                "org.mpris.MediaPlayer2.spotify", MPRIS_PATH, introspect=False
            )
            iface_cls.assert_called_with(mock_obj, MPRIS_PLAYER_IFACE)
            args, kwargs = mock_iface.SetPosition.call_args
            self.assertEqual(str(args[0]), "/org/mpris/Track/7")
            self.assertEqual(int(args[1]), 0)
            self.assertIn("reply_handler", kwargs)
            self.assertIn("error_handler", kwargs)

            self.assertTrue(watcher.set_position(player, 6_000_000))
            args2, _ = mock_iface.SetPosition.call_args
            self.assertEqual(int(args2[1]), 6_000_000)

    def test_seeked_signal_dispatches_to_callback(self) -> None:
        import dbus

        received = []
        watcher = MprisWatcher(
            bus=mock.MagicMock(),
            on_seeked=lambda info, pos_s: received.append((info.bus_name, pos_s)),
        )
        player = PlayerInfo(
            bus_name="org.mpris.MediaPlayer2.spotify",
            unique=":1.42",
            short_name="spotify",
        )
        watcher._players[player.bus_name] = player
        watcher._by_unique[player.unique] = player

        watcher._on_seeked(dbus.Int64(12_500_000), sender=":1.42")
        self.assertEqual(received, [("org.mpris.MediaPlayer2.spotify", 12.5)])


if __name__ == "__main__":
    unittest.main()
