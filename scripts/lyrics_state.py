#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import signal
import sys
from typing import Optional

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

BUS_NAME = "org.taskbarlyrics.Daemon"
OBJECT_PATH = "/org/taskbarlyrics/Daemon"
INTERFACE_NAME = "org.taskbarlyrics.Daemon1"


def _format_state(raw_json: str, compact: bool = False) -> str:
    data = json.loads(raw_json)
    if compact:
        return json.dumps(data, ensure_ascii=False)
    return json.dumps(data, indent=2, ensure_ascii=False)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect org.taskbarlyrics.Daemon state")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Subscribe to StateChanged signals and print each update",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Print single-line JSON instead of pretty-printed JSON",
    )
    args = parser.parse_args(argv)

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()

    try:
        obj = bus.get_object(BUS_NAME, OBJECT_PATH, introspect=False)
        iface = dbus.Interface(obj, INTERFACE_NAME)
        initial = str(iface.GetState())
    except dbus.DBusException as exc:
        print(f"Error calling {BUS_NAME}.GetState: {exc}", file=sys.stderr)
        return 1

    print(_format_state(initial, compact=args.compact), flush=True)

    if not args.watch:
        return 0

    loop = GLib.MainLoop()

    def _on_state_changed(state_json: str) -> None:
        print(_format_state(str(state_json), compact=args.compact), flush=True)

    bus.add_signal_receiver(
        _on_state_changed,
        signal_name="StateChanged",
        dbus_interface=INTERFACE_NAME,
        bus_name=BUS_NAME,
        path=OBJECT_PATH,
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
