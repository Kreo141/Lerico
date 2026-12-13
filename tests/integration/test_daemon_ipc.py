import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_LRC = REPO_ROOT / "tests" / "fixtures" / "b_song.lrc"
MOCK_MPRIS = REPO_ROOT / "scripts" / "mock_mpris.py"

EXPECTED_LINES = [
    "First line of the song",
    "Second line comes quickly",
    "Third line keeps moving",
    "Fourth line is right here",
    "Fifth line near the end",
    "Sixth line for good measure",
]


def _wait_for_bus_name(bus, name: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if bus.name_has_owner(name):
            return
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for D-Bus name {name}")


def _terminate_process(proc: subprocess.Popen) -> None:
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)
    finally:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


@unittest.skipUnless(
    os.environ.get("TASKBAR_LYRICS_DBUS_TEST") == "1",
    "Integration test requires TASKBAR_LYRICS_DBUS_TEST=1 under dbus-run-session",
)
class TestDaemonIpcIntegration(unittest.TestCase):
    def test_daemon_tracks_mock_mpris_and_emits_state_changes(self) -> None:
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib

        DBusGMainLoop(set_as_default=True)
        bus = dbus.SessionBus()

        with tempfile.TemporaryDirectory() as cache_dir:
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT / "daemon")
            env["PYTHONUNBUFFERED"] = "1"

            mock_proc = subprocess.Popen(
                [
                    sys.executable,
                    str(MOCK_MPRIS),
                    "--name",
                    "taskbarlyricsmock",
                    "--artist",
                    "Test Artist",
                    "--title",
                    "Test Song",
                    "--album",
                    "Test Album",
                    "--length",
                    "60.0",
                    "--start-pos",
                    "0.0",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            daemon_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "taskbar_lyrics",
                    "--fixture",
                    str(FIXTURE_LRC),
                    "--cache-dir",
                    cache_dir,
                    "--no-network",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            try:
                _wait_for_bus_name(bus, "org.mpris.MediaPlayer2.taskbarlyricsmock", timeout=5.0)
                _wait_for_bus_name(bus, "org.taskbarlyrics.Daemon", timeout=5.0)

                daemon_obj = bus.get_object(
                    "org.taskbarlyrics.Daemon", "/org/taskbarlyrics/Daemon", introspect=False
                )
                daemon_iface = dbus.Interface(daemon_obj, "org.taskbarlyrics.Daemon1")
                self.assertEqual(str(daemon_iface.Ping()), "1.0.0")

                mock_obj = bus.get_object(
                    "org.mpris.MediaPlayer2.taskbarlyricsmock",
                    "/org/mpris/MediaPlayer2",
                    introspect=False,
                )
                mock_player = dbus.Interface(mock_obj, "org.mpris.MediaPlayer2.Player")

                states = []
                loop = GLib.MainLoop()

                def _on_state_changed(raw_json: str) -> None:
                    states.append(json.loads(str(raw_json)))

                sig = bus.add_signal_receiver(
                    _on_state_changed,
                    signal_name="StateChanged",
                    dbus_interface="org.taskbarlyrics.Daemon1",
                    bus_name="org.taskbarlyrics.Daemon",
                    path="/org/taskbarlyrics/Daemon",
                )

                try:
                    # Capture initial state in case track discovery happened before signal subscription
                    initial_state = json.loads(str(daemon_iface.GetState()))
                    states.append(initial_state)

                    # Run main loop for ~4.2 seconds to observe line_index advance
                    GLib.timeout_add(4200, lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])
                    loop.run()

                    found_states = [
                        s
                        for s in states
                        if s.get("lyrics_status") == "found" and s.get("line_index", -1) >= 0
                    ]
                    self.assertTrue(
                        found_states,
                        f"Expected found lyrics states with line_index >= 0, got: {states}",
                    )
                    line_indices = [s["line_index"] for s in found_states]
                    self.assertGreater(
                        max(line_indices),
                        min(line_indices),
                        f"Expected line_index to increase over ~4s, got: {line_indices}",
                    )
                    for st in found_states:
                        idx = st["line_index"]
                        self.assertIsNotNone(st["line"])
                        self.assertEqual(st["line"]["text"], EXPECTED_LINES[idx])

                    # Verify Refetch() returns True and Seek() emits updated line_index
                    self.assertTrue(bool(daemon_iface.Refetch()))
                    states.clear()
                    mock_player.SetPosition(
                        dbus.ObjectPath("/org/mpris/MediaPlayer2/Track/1"),
                        dbus.Int64(5_000_000),  # 5.0s -> line index 4 ("Fifth line near the end")
                    )

                    def _wait_until(predicate, timeout_ms: int = 3000) -> None:
                        ids = {"timer": 0, "poll": 0}

                        def _on_timeout() -> bool:
                            ids["timer"] = 0
                            if loop.is_running():
                                loop.quit()
                            return GLib.SOURCE_REMOVE

                        def _check() -> bool:
                            if predicate():
                                ids["poll"] = 0
                                if loop.is_running():
                                    loop.quit()
                                return GLib.SOURCE_REMOVE
                            return GLib.SOURCE_CONTINUE

                        ids["timer"] = GLib.timeout_add(timeout_ms, _on_timeout)
                        ids["poll"] = GLib.timeout_add(30, _check)
                        try:
                            loop.run()
                        finally:
                            if ids["poll"] > 0:
                                GLib.source_remove(ids["poll"])
                                ids["poll"] = 0
                            if ids["timer"] > 0:
                                GLib.source_remove(ids["timer"])
                                ids["timer"] = 0

                    _wait_until(
                        lambda: any(s.get("line_index") == 4 for s in states)
                    )
                    seek_states = [s for s in states if s.get("line_index") == 4]
                    self.assertTrue(seek_states, f"Expected line_index 4 after SetPosition, got: {states}")
                    self.assertEqual(seek_states[-1]["line"]["text"], EXPECTED_LINES[4])

                    # Pause mock player and wait for Paused StateChanged
                    states.clear()
                    mock_player.Pause()
                    _wait_until(lambda: any(s.get("status") == "Paused" for s in states))
                    self.assertTrue(
                        any(s.get("status") == "Paused" for s in states),
                        f"Expected Paused state after Pause(), got: {states}",
                    )

                    # Verify second daemon instance exits with code 1 when bus name is taken
                    dup = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "taskbar_lyrics",
                            "--fixture",
                            str(FIXTURE_LRC),
                            "--cache-dir",
                            cache_dir,
                            "--no-network",
                        ],
                        cwd=str(REPO_ROOT),
                        env=env,
                        capture_output=True,
                        timeout=5.0,
                    )
                    self.assertEqual(dup.returncode, 1)

                    # Kill mock player and wait for NoPlayer StateChanged
                    states.clear()
                    _terminate_process(mock_proc)
                    _wait_until(lambda: any(s.get("status") == "NoPlayer" for s in states))
                    self.assertTrue(
                        any(s.get("status") == "NoPlayer" for s in states),
                        f"Expected NoPlayer state after killing mock, got: {states}",
                    )
                finally:
                    sig.remove()
            finally:
                _terminate_process(daemon_proc)
                _terminate_process(mock_proc)


if __name__ == "__main__":
    unittest.main()
