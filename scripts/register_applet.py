#!/usr/bin/env python3
"""Safely register or unregister the taskbar-lyrics@local Cinnamon panel applet."""

from __future__ import annotations

import argparse
import ast
from datetime import datetime
from pathlib import Path
import subprocess
import sys

SCHEMA = "org.cinnamon"
KEY_APPLETS = "enabled-applets"
KEY_NEXT_ID = "next-applet-id"
UUID = "taskbar-lyrics@local"


def _gsettings_get(key: str) -> str:
    res = subprocess.run(
        ["gsettings", "get", SCHEMA, key],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def _gsettings_set(key: str, value: str) -> None:
    subprocess.run(
        ["gsettings", "set", SCHEMA, key, value],
        check=True,
        capture_output=True,
        text=True,
    )


def _backup(raw_value: str) -> Path:
    cache_dir = Path.home() / ".cache" / "taskbar-lyrics"
    cache_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = cache_dir / f"enabled-applets.backup.{ts}"
    backup_path.write_text(raw_value + "\n", encoding="utf-8")
    return backup_path


def _parse_applets(raw_value: str) -> list[str]:
    parsed = ast.literal_eval(raw_value)
    if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
        raise ValueError(f"Unexpected enabled-applets format: {raw_value!r}")
    for entry in parsed:
        parts = entry.split(":")
        if len(parts) != 5:
            raise ValueError(f"Unexpected applet entry format (expected panel:zone:pos:uuid:id): {entry!r}")
    return parsed


def register(panel: str, zone: str, pos: int) -> int:
    raw = _gsettings_get(KEY_APPLETS)
    applets = _parse_applets(raw)
    backup_path = _backup(raw)

    existing = [e for e in applets if f":{UUID}:" in e]
    if existing:
        print(f"Already registered ({existing[0]}). Backup saved at {backup_path}")
        return 0

    next_id_raw = _gsettings_get(KEY_NEXT_ID)
    next_id = int(next_id_raw)
    max_existing_id = max((int(e.split(":")[4]) for e in applets), default=-1)
    if next_id <= max_existing_id:
        next_id = max_existing_id + 1

    new_entry = f"{panel}:{zone}:{pos}:{UUID}:{next_id}"
    new_applets = list(applets) + [new_entry]

    # Safety assertion: never drop any existing entry.
    assert set(applets).issubset(set(new_applets)), "Refusing to drop existing applets!"
    assert len(new_applets) == len(applets) + 1

    _gsettings_set(KEY_APPLETS, repr(new_applets))
    _gsettings_set(KEY_NEXT_ID, str(next_id + 1))
    print(f"Registered {new_entry} (next-applet-id={next_id + 1}). Backup saved at {backup_path}")
    return 0


def unregister() -> int:
    raw = _gsettings_get(KEY_APPLETS)
    applets = _parse_applets(raw)
    backup_path = _backup(raw)

    new_applets = [e for e in applets if f":{UUID}:" not in e]
    if len(new_applets) == len(applets):
        print(f"Applet {UUID} was not registered. Backup saved at {backup_path}")
        return 0

    _gsettings_set(KEY_APPLETS, repr(new_applets))
    print(f"Removed {UUID} from enabled-applets. Backup saved at {backup_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Register/unregister taskbar-lyrics Cinnamon applet")
    parser.add_argument("--remove", action="store_true", help="Remove taskbar-lyrics@local from enabled-applets")
    parser.add_argument("--panel", default="panel1", help="Panel name (default: panel1)")
    parser.add_argument("--zone", default="right", choices=["left", "center", "right"], help="Panel zone")
    parser.add_argument("--pos", type=int, default=0, help="Position in zone (default: 0)")
    args = parser.parse_args()

    try:
        if args.remove:
            return unregister()
        return register(args.panel, args.zone, args.pos)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
