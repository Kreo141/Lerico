from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, Optional

import dbus
import dbus.exceptions
import dbus.service

from . import __version__

logger = logging.getLogger(__name__)

BUS_NAME = "org.taskbarlyrics.Daemon"
OBJECT_PATH = "/org/taskbarlyrics/Daemon"
INTERFACE_NAME = "org.taskbarlyrics.Daemon1"


class BusNameTakenError(RuntimeError):
    """Raised when org.taskbarlyrics.Daemon is already owned on the session bus."""


class LyricsService(dbus.service.Object):
    """Session D-Bus IPC service for taskbar-lyrics."""

    def __init__(
        self,
        bus: dbus.Bus,
        get_state_fn: Callable[[], Dict[str, Any]],
        refetch_fn: Callable[[], bool],
        command_fn: Optional[Callable[[Dict[str, Any]], bool]] = None,
    ) -> None:
        try:
            self._bus_name = dbus.service.BusName(BUS_NAME, bus=bus, do_not_queue=True)
        except dbus.exceptions.NameExistsException as exc:
            raise BusNameTakenError(f"D-Bus name {BUS_NAME} is already taken") from exc

        super().__init__(self._bus_name, OBJECT_PATH)
        self._get_state_fn = get_state_fn
        self._refetch_fn = refetch_fn
        self._command_fn = command_fn

    @dbus.service.method(INTERFACE_NAME, in_signature="", out_signature="s")
    def GetState(self) -> str:
        """Return current daemon state serialized as JSON."""
        return json.dumps(self._get_state_fn(), ensure_ascii=False)

    @dbus.service.method(INTERFACE_NAME, in_signature="", out_signature="b")
    def Refetch(self) -> bool:
        """Invalidate cache for active track and trigger a fresh lookup."""
        return bool(self._refetch_fn())

    @dbus.service.method(INTERFACE_NAME, in_signature="", out_signature="s")
    def Ping(self) -> str:
        """Return the daemon version string."""
        return __version__

    @dbus.service.method(INTERFACE_NAME, in_signature="s", out_signature="b")
    def Command(self, payload_json: str) -> bool:
        """Execute a JSON-encoded command payload."""
        if self._command_fn is None:
            return False
        try:
            payload = json.loads(str(payload_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        return bool(self._command_fn(payload))

    @dbus.service.method(INTERFACE_NAME, in_signature="x", out_signature="b")
    def Seek(self, position_ms: int) -> bool:
        """Seek active player to position_ms (milliseconds)."""
        if self._command_fn is None:
            return False
        return bool(self._command_fn({"action": "seek", "position_ms": int(position_ms)}))

    @dbus.service.signal(INTERFACE_NAME, signature="s")
    def StateChanged(self, state_json: str) -> None:
        """Signal emitted on discrete state transitions."""
        pass

    def emit_state(self, state: Dict[str, Any]) -> None:
        """Serialize state and emit StateChanged over D-Bus."""
        self.StateChanged(json.dumps(state, ensure_ascii=False))
