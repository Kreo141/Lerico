from __future__ import annotations

from dataclasses import dataclass, field
import logging
import math
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

import dbus

logger = logging.getLogger(__name__)

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
DBUS_PROPS_IFACE = "org.freedesktop.DBus.Properties"
DBUS_SERVICE = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"


def dbus_to_python(value: Any) -> Any:
    """Recursively convert dbus-python types into plain Python primitives."""
    if isinstance(value, dbus.Boolean):
        return bool(value)
    if isinstance(value, (dbus.String, dbus.ObjectPath, dbus.Signature)):
        return str(value)
    if isinstance(
        value,
        (
            dbus.Byte,
            dbus.Int16,
            dbus.Int32,
            dbus.Int64,
            dbus.UInt16,
            dbus.UInt32,
            dbus.UInt64,
        ),
    ):
        return int(value)
    if isinstance(value, dbus.Double):
        return float(value)
    if isinstance(value, dbus.Dictionary):
        return {dbus_to_python(k): dbus_to_python(v) for k, v in value.items()}
    if isinstance(value, (dbus.Array, dbus.Struct, list, tuple)):
        return [dbus_to_python(item) for item in value]
    if isinstance(value, dict):
        return {dbus_to_python(k): dbus_to_python(v) for k, v in value.items()}
    return value


@dataclass
class TrackMetadata:
    """Normalized MPRIS track metadata."""

    trackid: str = ""
    artist: str = ""
    title: str = ""
    album: str = ""
    length_s: float = 0.0
    url: str = ""
    length_us: int = 0
    art_url: str = ""


@dataclass
class PlayerInfo:
    """Tracked MPRIS media player state."""

    bus_name: str
    unique: str
    short_name: str
    status: str = "Stopped"
    metadata: TrackMetadata = field(default_factory=TrackMetadata)
    rate: float = 1.0
    last_playing_ts: float = 0.0
    last_change_ts: float = 0.0


def parse_metadata(raw: Optional[Dict[str, Any]]) -> TrackMetadata:
    """Convert an MPRIS Metadata dictionary into TrackMetadata."""
    if not isinstance(raw, dict):
        return TrackMetadata()

    data = dbus_to_python(raw)

    raw_trackid = data.get("mpris:trackid", "")
    trackid = str(raw_trackid) if raw_trackid is not None else ""

    raw_artist = data.get("xesam:artist", "")
    if isinstance(raw_artist, (list, tuple)):
        artist = ", ".join(str(a).strip() for a in raw_artist if str(a).strip())
    elif raw_artist is not None:
        artist = str(raw_artist).strip()
    else:
        artist = ""

    raw_title = data.get("xesam:title", "")
    title = str(raw_title).strip() if raw_title is not None else ""

    raw_album = data.get("xesam:album", "")
    album = str(raw_album).strip() if raw_album is not None else ""

    raw_url = data.get("xesam:url", "")
    url = str(raw_url) if raw_url is not None else ""

    raw_art_url = data.get("mpris:artUrl", "")
    art_url = str(raw_art_url).strip() if raw_art_url is not None else ""

    raw_len = data.get("mpris:length", 0)
    length_us = 0
    length_s = 0.0
    if isinstance(raw_len, (int, float)) and raw_len > 0:
        length_us = int(raw_len)
        length_s = float(raw_len) / 1_000_000.0

    return TrackMetadata(
        trackid=trackid,
        artist=artist,
        title=title,
        album=album,
        length_s=length_s,
        url=url,
        length_us=length_us,
        art_url=art_url,
    )


def extract_short_name(bus_name: str) -> str:
    """Extract the player short name from an org.mpris.MediaPlayer2.<name> bus name."""
    if bus_name.startswith(MPRIS_PREFIX):
        return bus_name[len(MPRIS_PREFIX) :]
    return bus_name


def is_ignored_player(bus_name: str, ignore_players: Iterable[str]) -> bool:
    """Return True if bus_name is in the configured ignore list."""
    short = extract_short_name(bus_name)
    base = short.split(".", 1)[0]
    for entry in ignore_players:
        ign = entry.strip()
        if not ign:
            continue
        if short == ign or base == ign or bus_name == ign:
            return True
    return False


def select_active(players: Iterable[PlayerInfo]) -> Optional[PlayerInfo]:
    """Select the active player: most recent last_playing_ts among Playing, else most recently changed Paused, else None."""
    player_list = list(players)
    playing = [p for p in player_list if p.status == "Playing"]
    if playing:
        return max(playing, key=lambda p: (p.last_playing_ts, p.last_change_ts, p.bus_name))

    paused = [p for p in player_list if p.status == "Paused"]
    if paused:
        return max(paused, key=lambda p: (p.last_change_ts, p.last_playing_ts, p.bus_name))

    return None


class MprisWatcher:
    """Tracks MPRIS2 players on the session D-Bus and forwards updates asynchronously."""

    def __init__(
        self,
        bus: dbus.Bus,
        ignore_players: Optional[Iterable[str]] = None,
        now: Callable[[], float] = time.monotonic,
        on_update: Optional[Callable[[PlayerInfo, Set[str], Optional[float]], None]] = None,
        on_seeked: Optional[Callable[[PlayerInfo, float], None]] = None,
        on_removed: Optional[Callable[[PlayerInfo], None]] = None,
    ) -> None:
        self._bus = bus
        self._ignore_players: List[str] = list(ignore_players or [])
        self._now = now
        self._on_update = on_update
        self._on_seeked_cb = on_seeked
        self._on_removed = on_removed

        self._players: Dict[str, PlayerInfo] = {}
        self._by_unique: Dict[str, PlayerInfo] = {}
        self._signal_matches: List[Any] = []

    @property
    def players(self) -> Dict[str, PlayerInfo]:
        return self._players

    def start(self) -> None:
        """Subscribe to D-Bus signals and enumerate existing MPRIS players."""
        self._signal_matches.append(
            self._bus.add_signal_receiver(
                self._on_name_owner_changed,
                signal_name="NameOwnerChanged",
                dbus_interface=DBUS_SERVICE,
                bus_name=DBUS_SERVICE,
                path=DBUS_PATH,
            )
        )
        self._signal_matches.append(
            self._bus.add_signal_receiver(
                self._on_properties_changed,
                signal_name="PropertiesChanged",
                dbus_interface=DBUS_PROPS_IFACE,
                path=MPRIS_PATH,
                sender_keyword="sender",
            )
        )
        self._signal_matches.append(
            self._bus.add_signal_receiver(
                self._on_seeked,
                signal_name="Seeked",
                dbus_interface=MPRIS_PLAYER_IFACE,
                path=MPRIS_PATH,
                sender_keyword="sender",
            )
        )

        dbus_obj = self._bus.get_object(DBUS_SERVICE, DBUS_PATH, introspect=False)
        dbus_iface = dbus.Interface(dbus_obj, DBUS_SERVICE)
        dbus_iface.ListNames(
            reply_handler=self._on_list_names,
            error_handler=lambda err: logger.warning("ListNames failed: %s", err),
        )

    def stop(self) -> None:
        """Remove registered D-Bus signal receivers."""
        for match in self._signal_matches:
            try:
                match.remove()
            except Exception:
                pass
        self._signal_matches.clear()

    def _is_tracked_name(self, bus_name: str) -> bool:
        if not bus_name.startswith(MPRIS_PREFIX):
            return False
        return not is_ignored_player(bus_name, self._ignore_players)

    def _on_list_names(self, names: Any) -> None:
        for raw_name in names:
            name = str(raw_name)
            if not self._is_tracked_name(name):
                continue
            dbus_obj = self._bus.get_object(DBUS_SERVICE, DBUS_PATH, introspect=False)
            dbus_iface = dbus.Interface(dbus_obj, DBUS_SERVICE)
            dbus_iface.GetNameOwner(
                name,
                reply_handler=lambda owner, bus_name=name: self._add_player(bus_name, str(owner)),
                error_handler=lambda _err, bus_name=name: logger.debug(
                    "GetNameOwner failed for %s", bus_name
                ),
            )

    def _on_name_owner_changed(self, name: Any, old_owner: Any, new_owner: Any) -> None:
        bus_name = str(name)
        old_u = str(old_owner)
        new_u = str(new_owner)
        if not self._is_tracked_name(bus_name):
            return

        if old_u:
            existing = self._by_unique.get(old_u)
            if existing is not None and existing.bus_name == bus_name:
                self._by_unique.pop(old_u, None)

        if new_u:
            self._add_player(bus_name, new_u)
        else:
            removed = self._players.pop(bus_name, None)
            if removed is not None:
                if removed.unique and self._by_unique.get(removed.unique) is removed:
                    self._by_unique.pop(removed.unique, None)
                if self._on_removed is not None:
                    self._on_removed(removed)

    def _add_player(self, bus_name: str, unique: str) -> None:
        if not unique:
            return
        ts = float(self._now())
        info = self._players.get(bus_name)
        if info is None:
            info = PlayerInfo(
                bus_name=bus_name,
                unique=unique,
                short_name=extract_short_name(bus_name),
                last_change_ts=ts,
            )
            self._players[bus_name] = info
        else:
            if info.unique and self._by_unique.get(info.unique) is info:
                self._by_unique.pop(info.unique, None)
            info.unique = unique
            info.last_change_ts = ts
        self._by_unique[unique] = info
        self._fetch_all_properties(info)

    def _fetch_all_properties(self, info: PlayerInfo) -> None:
        target = info.unique or info.bus_name
        try:
            obj = self._bus.get_object(target, MPRIS_PATH, introspect=False)
            iface = dbus.Interface(obj, DBUS_PROPS_IFACE)
            iface.GetAll(
                MPRIS_PLAYER_IFACE,
                reply_handler=lambda props, p=info: self._on_get_all(p, props),
                error_handler=lambda err, p=info: logger.debug(
                    "GetAll failed for %s: %s", p.bus_name, err
                ),
            )
        except dbus.DBusException as exc:
            logger.debug("Failed to initiate GetAll for %s: %s", info.bus_name, exc)

    def _on_get_all(self, info: PlayerInfo, raw_props: Any) -> None:
        if self._players.get(info.bus_name) is not info:
            return
        props = dbus_to_python(raw_props)
        if not isinstance(props, dict):
            return

        ts = float(self._now())
        info.last_change_ts = ts
        changed_keys: Set[str] = set()

        if "PlaybackStatus" in props:
            info.status = str(props["PlaybackStatus"])
            if info.status == "Playing":
                info.last_playing_ts = ts
            changed_keys.add("PlaybackStatus")

        if "Rate" in props:
            try:
                rate = float(props["Rate"])
                info.rate = rate if math.isfinite(rate) else 1.0
            except (TypeError, ValueError):
                info.rate = 1.0
            changed_keys.add("Rate")

        if "Metadata" in props and isinstance(props["Metadata"], dict):
            info.metadata = parse_metadata(props["Metadata"])
            changed_keys.add("Metadata")

        initial_pos: Optional[float] = None
        if "Position" in props:
            try:
                initial_pos = float(props["Position"]) / 1_000_000.0
            except (TypeError, ValueError):
                initial_pos = None

        if self._on_update is not None:
            self._on_update(info, changed_keys, initial_pos)

    def _on_properties_changed(
        self,
        interface_name: Any,
        changed_props: Any,
        invalidated_props: Any,
        sender: Optional[str] = None,
    ) -> None:
        if str(interface_name) != MPRIS_PLAYER_IFACE:
            return
        if not sender:
            return
        info = self._by_unique.get(str(sender))
        if info is None:
            return

        changed = dbus_to_python(changed_props)
        invalidated = dbus_to_python(invalidated_props) or []
        if not isinstance(changed, dict):
            changed = {}

        ts = float(self._now())
        info.last_change_ts = ts
        changed_keys: Set[str] = set()

        if "PlaybackStatus" in changed:
            info.status = str(changed["PlaybackStatus"])
            if info.status == "Playing":
                info.last_playing_ts = ts
            changed_keys.add("PlaybackStatus")

        if "Rate" in changed:
            try:
                rate = float(changed["Rate"])
                info.rate = rate if math.isfinite(rate) else 1.0
            except (TypeError, ValueError):
                pass
            changed_keys.add("Rate")

        if "Metadata" in changed and isinstance(changed["Metadata"], dict):
            info.metadata = parse_metadata(changed["Metadata"])
            changed_keys.add("Metadata")

        pos_s: Optional[float] = None
        if "Position" in changed:
            try:
                pos_s = float(changed["Position"]) / 1_000_000.0
            except (TypeError, ValueError):
                pos_s = None

        if any(k in ("PlaybackStatus", "Metadata", "Rate") for k in invalidated):
            self._fetch_all_properties(info)

        if (changed_keys or pos_s is not None) and self._on_update is not None:
            self._on_update(info, changed_keys, pos_s)

    def _on_seeked(self, position_us: Any, sender: Optional[str] = None) -> None:
        if not sender:
            return
        info = self._by_unique.get(str(sender))
        if info is None:
            return
        try:
            pos_s = float(dbus_to_python(position_us)) / 1_000_000.0
        except (TypeError, ValueError):
            return
        if self._on_seeked_cb is not None:
            self._on_seeked_cb(info, pos_s)

    def request_position(
        self, player: PlayerInfo, cb: Callable[[Optional[float]], None]
    ) -> None:
        """Asynchronously query Position (seconds) for the given player via Properties.Get."""
        target = player.unique or player.bus_name
        try:
            obj = self._bus.get_object(target, MPRIS_PATH, introspect=False)
            iface = dbus.Interface(obj, DBUS_PROPS_IFACE)
            iface.Get(
                MPRIS_PLAYER_IFACE,
                "Position",
                reply_handler=lambda val: cb(float(dbus_to_python(val)) / 1_000_000.0),
                error_handler=lambda _err: cb(None),
            )
        except dbus.DBusException:
            cb(None)

    def set_position(self, player: PlayerInfo, position_us: int) -> bool:
        """Asynchronously seek the given player to position_us via MPRIS SetPosition."""
        pos_us = max(0, int(position_us))
        if not player.metadata.trackid:
            return False
        try:
            obj = self._bus.get_object(player.bus_name, MPRIS_PATH, introspect=False)
            iface = dbus.Interface(obj, MPRIS_PLAYER_IFACE)
            iface.SetPosition(
                dbus.ObjectPath(player.metadata.trackid),
                dbus.Int64(pos_us),
                reply_handler=lambda *args: None,
                error_handler=lambda err: logger.debug(
                    "SetPosition failed for %s: %s", player.bus_name, err
                ),
            )
            return True
        except (dbus.DBusException, ValueError) as exc:
            logger.debug("Failed to initiate SetPosition for %s: %s", player.bus_name, exc)
            return False
