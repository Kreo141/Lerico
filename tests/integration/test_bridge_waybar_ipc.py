import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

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


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_bus_name(bus, name: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if bus.name_has_owner(name):
            return
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for D-Bus name {name}")


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict | None]:
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = None
        return err.code, payload


def _wait_for_bridge_ready(base_url: str, timeout: float = 6.0) -> dict:
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
        try:
            status, payload = _http_request(f"{base_url}/health", timeout=1.0)
            if status == 200 and payload and payload.get("daemon_available") is True:
                return payload
        except Exception as exc:
            last_err = exc
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for bridge readiness at {base_url}: {last_err}")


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


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


@unittest.skipUnless(
    os.environ.get("TASKBAR_LYRICS_DBUS_TEST") == "1",
    "Integration test requires TASKBAR_LYRICS_DBUS_TEST=1 under dbus-run-session",
)
class TestBridgeWaybarXfceIpc(unittest.TestCase):
    def test_bridge_http_waybar_and_xfce_end_to_end(self) -> None:
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop

        DBusGMainLoop(set_as_default=True)
        bus = dbus.SessionBus()
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"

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
            bridge_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "taskbar_lyrics.bridge",
                    "serve",
                    "--port",
                    str(port),
                ],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            try:
                _wait_for_bus_name(bus, "org.mpris.MediaPlayer2.taskbarlyricsmock", timeout=5.0)
                _wait_for_bus_name(bus, "org.taskbarlyrics.Daemon", timeout=5.0)
                health = _wait_for_bridge_ready(base_url, timeout=6.0)
                self.assertTrue(health["ok"])
                self.assertTrue(health["daemon_available"])
                self.assertIn("version", health)
                self.assertIn("bridge_rev", health)

                # Wait until daemon finishes loading fixture lyrics and enters a lyric line.
                state = None
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    code, payload = _http_request(f"{base_url}/state")
                    self.assertEqual(code, 200)
                    assert payload is not None
                    if payload.get("lyrics_status") == "found" and payload.get("line_index", -1) >= 0:
                        state = payload
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(state, "Timed out waiting for found lyrics via bridge /state")
                assert state is not None
                self.assertTrue(state["daemon_available"])
                self.assertIsInstance(state["bridge_monotonic"], (int, float))
                self.assertIsInstance(state["bridge_rev"], int)
                self.assertIn(state["line"]["text"], EXPECTED_LINES)

                # Long-poll /events wakes up on the next line transition.
                initial_rev = state["bridge_rev"]
                code, next_state = _http_request(
                    f"{base_url}/events?since_rev={initial_rev}&timeout=5",
                    timeout=7.0,
                )
                self.assertEqual(code, 200, "Expected /events to wake up on state change")
                assert next_state is not None
                self.assertGreater(next_state["bridge_rev"], initial_rev)

                # Security checks: Origin header and missing X-Lerico-Client must be rejected with 403.
                code, _ = _http_request(
                    f"{base_url}/state",
                    headers={"Origin": "https://evil.example"},
                )
                self.assertEqual(code, 403)

                code, _ = _http_request(
                    f"{base_url}/seek",
                    method="POST",
                    headers={"Content-Type": "application/json"},
                    body=json.dumps({"position_ms": 5000}).encode("utf-8"),
                )
                self.assertEqual(code, 403)

                code, _ = _http_request(
                    f"{base_url}/refetch",
                    method="POST",
                )
                self.assertEqual(code, 403)

                code, _ = _http_request(f"{base_url}/state", method="OPTIONS")
                self.assertEqual(code, 403)

                # POST /seek with X-Lerico-Client advances line_index.
                code, seek_resp = _http_request(
                    f"{base_url}/seek",
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-Lerico-Client": "test",
                    },
                    body=json.dumps({"position_ms": 5000}).encode("utf-8"),
                )
                self.assertEqual(code, 200)
                self.assertEqual(seek_resp, {"ok": True})

                seek_state = None
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline:
                    code, payload = _http_request(f"{base_url}/state")
                    self.assertEqual(code, 200)
                    assert payload is not None
                    if payload.get("line_index", -1) >= 4:
                        seek_state = payload
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(seek_state, "Expected line_index >= 4 after POST /seek(5000)")

                # POST /refetch with X-Lerico-Client succeeds.
                code, refetch_resp = _http_request(
                    f"{base_url}/refetch",
                    method="POST",
                    headers={"X-Lerico-Client": "test"},
                )
                self.assertEqual(code, 200)
                assert refetch_resp is not None
                self.assertTrue(refetch_resp.get("ok"))

                # Wait for refetch reload to settle back into found state before polling CLI frontends.
                settled = False
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline:
                    code, payload = _http_request(f"{base_url}/state")
                    self.assertEqual(code, 200)
                    assert payload is not None
                    if payload.get("lyrics_status") == "found" and payload.get("line_index", -1) >= 0:
                        settled = True
                        break
                    time.sleep(0.05)
                self.assertTrue(settled, "Expected lyrics to reload to found state after POST /refetch")

                # Waybar --once returns valid JSON containing lyric text.
                wb = subprocess.run(
                    [sys.executable, "-m", "taskbar_lyrics.waybar", "--once"],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(wb.returncode, 0, wb.stderr)
                wb_data = json.loads(wb.stdout)
                for key in ("text", "tooltip", "class", "percentage"):
                    self.assertIn(key, wb_data)
                wb_plain = _strip_tags(wb_data["text"])
                self.assertTrue(
                    any(line in wb_plain for line in EXPECTED_LINES),
                    f"Expected lyric line in Waybar text, got: {wb_data!r}",
                )

                # XFCE GenMon returns valid <txt>/<tool>/<txtclick> XML.
                xf = subprocess.run(
                    [sys.executable, "-m", "taskbar_lyrics.xfce"],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(xf.returncode, 0, xf.stderr)
                self.assertIn("<txt>", xf.stdout)
                self.assertIn("</txt>", xf.stdout)
                self.assertIn("<tool>", xf.stdout)
                self.assertIn("</tool>", xf.stdout)
                self.assertIn("<txtclick>", xf.stdout)
                self.assertIn("</txtclick>", xf.stdout)
                wrapped = ET.fromstring(f"<genmon>{xf.stdout}</genmon>")
                txt_el = wrapped.find("txt")
                self.assertIsNotNone(txt_el)
                self.assertTrue(
                    any(line in "".join(txt_el.itertext()) for line in EXPECTED_LINES),
                    f"Expected lyric line in XFCE XML, got: {xf.stdout!r}",
                )
            finally:
                _terminate_process(bridge_proc)
                _terminate_process(daemon_proc)
                _terminate_process(mock_proc)


if __name__ == "__main__":
    unittest.main()
