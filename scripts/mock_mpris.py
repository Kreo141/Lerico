#!/usr/bin/env python3
from __future__ import annotations

import argparse
import signal
import sys
import time
from typing import Any, Dict, Optional

import dbus
import dbus.exceptions
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

MPRIS_PATH = "/org/mpris/MediaPlayer2"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"


class MockMprisPlayer(dbus.service.Object):
    """D-Bus MPRIS2 mock media player backed by a monotonic clock."""

    def __init__(
        self,
        bus: dbus.Bus,
        *,
        name: str,
        artist: str,
        title: str,
        album: str,
        length: float,
        start_pos: float,
        status: str = "Playing",
        art_url: str = "",
        loop: Optional[GLib.MainLoop] = None,
    ) -> None:
        bus_name_str = f"org.mpris.MediaPlayer2.{name}"
        self._bus_name = dbus.service.BusName(bus_name_str, bus=bus, do_not_queue=True)
        super().__init__(self._bus_name, MPRIS_PATH)

        self._loop = loop
        self._identity = name
        self._track_id = dbus.ObjectPath("/org/mpris/MediaPlayer2/Track/1")
        self._artist = artist
        self._title = title
        self._album = album
        self._length = max(0.0, float(length))
        self._art_url = art_url
        self._status = status
        self._rate = 1.0
        self._anchor_pos = self._clamp_pos(float(start_pos))
        self._anchor_mono = time.monotonic()

    def _clamp_pos(self, pos: float) -> float:
        if pos < 0.0:
            pos = 0.0
        if self._length > 0.0 and pos > self._length:
            pos = self._length
        return pos

    def _current_pos(self) -> float:
        pos = self._anchor_pos
        if self._status == "Playing":
            pos += (time.monotonic() - self._anchor_mono) * self._rate
        return self._clamp_pos(pos)

    def _reanchor(self, pos: Optional[float] = None) -> float:
        cur = self._current_pos() if pos is None else self._clamp_pos(pos)
        self._anchor_pos = cur
        self._anchor_mono = time.monotonic()
        return cur

    def _metadata_dict(self) -> dbus.Dictionary:
        artists = (
            dbus.Array([dbus.String(self._artist)], signature="s")
            if self._artist
            else dbus.Array([], signature="s")
        )
        meta: Dict[str, Any] = {
            "mpris:trackid": self._track_id,
            "mpris:length": dbus.Int64(int(round(self._length * 1_000_000))),
            "xesam:artist": artists,
            "xesam:title": dbus.String(self._title),
            "xesam:album": dbus.String(self._album),
        }
        if self._art_url:
            meta["mpris:artUrl"] = dbus.String(self._art_url)
        return dbus.Dictionary(meta, signature="sv")

    def _root_props(self) -> Dict[str, Any]:
        return {
            "CanQuit": dbus.Boolean(True),
            "CanRaise": dbus.Boolean(False),
            "HasTrackList": dbus.Boolean(False),
            "Identity": dbus.String(self._identity),
            "SupportedUriSchemes": dbus.Array([], signature="s"),
            "SupportedMimeTypes": dbus.Array([], signature="s"),
        }

    def _player_props(self) -> Dict[str, Any]:
        return {
            "PlaybackStatus": dbus.String(self._status),
            "Rate": dbus.Double(self._rate),
            "Metadata": self._metadata_dict(),
            "Position": dbus.Int64(int(round(self._current_pos() * 1_000_000))),
            "MinimumRate": dbus.Double(0.25),
            "MaximumRate": dbus.Double(4.0),
            "CanGoNext": dbus.Boolean(True),
            "CanGoPrevious": dbus.Boolean(True),
            "CanPlay": dbus.Boolean(True),
            "CanPause": dbus.Boolean(True),
            "CanSeek": dbus.Boolean(True),
            "CanControl": dbus.Boolean(True),
        }

    # --- org.freedesktop.DBus.Properties ---

    @dbus.service.method(PROPS_IFACE, in_signature="ss", out_signature="v")
    def Get(self, interface_name: str, property_name: str) -> Any:
        props = self.GetAll(interface_name)
        if property_name not in props:
            raise dbus.exceptions.DBusException(
                f"Unknown property {interface_name}.{property_name}"
            )
        return props[property_name]

    @dbus.service.method(PROPS_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface_name: str) -> dbus.Dictionary:
        if interface_name == ROOT_IFACE:
            return dbus.Dictionary(self._root_props(), signature="sv")
        if interface_name == PLAYER_IFACE:
            return dbus.Dictionary(self._player_props(), signature="sv")
        raise dbus.exceptions.DBusException(f"Unknown interface {interface_name}")

    @dbus.service.method(PROPS_IFACE, in_signature="ssv", out_signature="")
    def Set(self, interface_name: str, property_name: str, value: Any) -> None:
        if interface_name != PLAYER_IFACE:
            raise dbus.exceptions.DBusException(f"Read-only interface {interface_name}")
        if property_name == "Rate":
            self._reanchor()
            self._rate = float(value)
            self.PropertiesChanged(
                PLAYER_IFACE,
                dbus.Dictionary({"Rate": dbus.Double(self._rate)}, signature="sv"),
                dbus.Array([], signature="s"),
            )
            return
        raise dbus.exceptions.DBusException(f"Property {property_name} is not writable")

    @dbus.service.signal(PROPS_IFACE, signature="sa{sv}as")
    def PropertiesChanged(
        self,
        interface_name: str,
        changed_properties: dbus.Dictionary,
        invalidated_properties: dbus.Array,
    ) -> None:
        pass

    # --- org.mpris.MediaPlayer2 ---

    @dbus.service.method(ROOT_IFACE, in_signature="", out_signature="")
    def Raise(self) -> None:
        pass

    @dbus.service.method(ROOT_IFACE, in_signature="", out_signature="")
    def Quit(self) -> None:
        if self._loop is not None and self._loop.is_running():
            self._loop.quit()

    # --- org.mpris.MediaPlayer2.Player ---

    @dbus.service.method(PLAYER_IFACE, in_signature="", out_signature="")
    def Play(self) -> None:
        self._reanchor()
        if self._status != "Playing":
            self._status = "Playing"
            self.PropertiesChanged(
                PLAYER_IFACE,
                dbus.Dictionary({"PlaybackStatus": dbus.String("Playing")}, signature="sv"),
                dbus.Array([], signature="s"),
            )

    @dbus.service.method(PLAYER_IFACE, in_signature="", out_signature="")
    def Pause(self) -> None:
        self._reanchor()
        if self._status != "Paused":
            self._status = "Paused"
            self.PropertiesChanged(
                PLAYER_IFACE,
                dbus.Dictionary({"PlaybackStatus": dbus.String("Paused")}, signature="sv"),
                dbus.Array([], signature="s"),
            )

    @dbus.service.method(PLAYER_IFACE, in_signature="", out_signature="")
    def PlayPause(self) -> None:
        if self._status == "Playing":
            self.Pause()
        else:
            self.Play()

    @dbus.service.method(PLAYER_IFACE, in_signature="", out_signature="")
    def Stop(self) -> None:
        self._reanchor(0.0)
        if self._status != "Stopped":
            self._status = "Stopped"
            self.PropertiesChanged(
                PLAYER_IFACE,
                dbus.Dictionary({"PlaybackStatus": dbus.String("Stopped")}, signature="sv"),
                dbus.Array([], signature="s"),
            )

    @dbus.service.method(PLAYER_IFACE, in_signature="x", out_signature="")
    def Seek(self, offset_us: int) -> None:
        new_pos = self._reanchor(self._current_pos() + float(offset_us) / 1_000_000.0)
        self.Seeked(dbus.Int64(int(round(new_pos * 1_000_000))))

    @dbus.service.method(PLAYER_IFACE, in_signature="ox", out_signature="")
    def SetPosition(self, track_id: str, position_us: int) -> None:
        if str(track_id) != str(self._track_id):
            return
        new_pos = self._reanchor(float(position_us) / 1_000_000.0)
        self.Seeked(dbus.Int64(int(round(new_pos * 1_000_000))))

    @dbus.service.signal(PLAYER_IFACE, signature="x")
    def Seeked(self, position_us: int) -> None:
        pass


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mock MPRIS2 media player on session D-Bus")
    parser.add_argument("--name", default="taskbarlyricsmock", help="MPRIS player suffix")
    parser.add_argument("--artist", default="Mock Artist", help="Track artist")
    parser.add_argument("--title", default="Mock Title", help="Track title")
    parser.add_argument("--album", default="Mock Album", help="Track album")
    parser.add_argument("--length", type=float, default=213.5, help="Track length in seconds")
    parser.add_argument("--start-pos", type=float, default=0.0, help="Initial position in seconds")
    parser.add_argument("--art-url", default="", help="Track album art URL (mpris:artUrl)")
    parser.add_argument(
        "--pause-after",
        type=float,
        default=None,
        help="Automatically pause after N seconds",
    )
    parser.add_argument(
        "--quit-after",
        type=float,
        default=None,
        help="Automatically quit after N seconds",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    loop = GLib.MainLoop()

    player = MockMprisPlayer(
        bus,
        name=args.name,
        artist=args.artist,
        title=args.title,
        album=args.album,
        length=args.length,
        start_pos=args.start_pos,
        art_url=args.art_url,
        loop=loop,
    )

    if args.pause_after is not None:
        GLib.timeout_add(
            max(1, int(args.pause_after * 1000)),
            lambda: (player.Pause(), GLib.SOURCE_REMOVE)[1],
        )

    if args.quit_after is not None:
        GLib.timeout_add(
            max(1, int(args.quit_after * 1000)),
            lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1],
        )

    def _shutdown(_signum: int = 0) -> bool:
        if loop.is_running():
            loop.quit()
        return GLib.SOURCE_REMOVE

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _shutdown, signal.SIGINT)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _shutdown, signal.SIGTERM)

    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
