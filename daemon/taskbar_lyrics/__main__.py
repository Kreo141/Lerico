from __future__ import annotations

import argparse
import logging
from pathlib import Path
import signal
import sys
from typing import List, Optional

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from .cache import LyricsCache
from .config import load_config
from .daemon import LyricsDaemon
from .ipc import BusNameTakenError


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="taskbar_lyrics",
        description="MPRIS synced lyrics D-Bus daemon for taskbar-lyrics",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging to stderr",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Override cache root directory",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config.json",
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=None,
        help="LRC fixture file returned for every track lookup",
    )
    parser.add_argument(
        "--no-network",
        action="store_true",
        help="Disable network provider requests (cache-only)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    logger = logging.getLogger("taskbar_lyrics")

    if args.fixture is not None and not args.fixture.exists():
        logger.error("Fixture file does not exist: %s", args.fixture)
        return 1

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()

    config = load_config(args.config)
    cache = LyricsCache(
        root=args.cache_dir,
        negative_ttl=config.negative_ttl_seconds,
    )

    try:
        daemon = LyricsDaemon(
            bus=bus,
            config=config,
            cache=cache,
            fixture_path=args.fixture,
            no_network=args.no_network,
        )
    except BusNameTakenError as exc:
        logger.error("%s", exc)
        return 1

    loop = GLib.MainLoop()

    def _shutdown(_signum: int = 0) -> bool:
        if loop.is_running():
            loop.quit()
        return GLib.SOURCE_REMOVE

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _shutdown, signal.SIGINT)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _shutdown, signal.SIGTERM)

    daemon.start()
    try:
        loop.run()
    finally:
        daemon.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
