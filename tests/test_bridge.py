from contextlib import redirect_stdout
import http.client
import io
import json
import threading
import time
import unittest

from taskbar_lyrics import bridge


class TestBridgeStateStore(unittest.TestCase):
    def test_defaults_update_and_unavailable(self) -> None:
        store = bridge.BridgeStateStore()
        snap = store.snapshot()
        self.assertEqual(snap["status"], "NoPlayer")
        self.assertEqual(snap["seq"], 0)
        self.assertFalse(snap["daemon_available"])
        self.assertEqual(snap["bridge_rev"], 0)
        self.assertIsInstance(snap["bridge_monotonic"], float)
        self.assertEqual(
            snap["track"],
            {"artist": "", "title": "", "album": "", "length": 0.0, "art_path": "", "accent_color": ""},
        )

        # Calling set_unavailable when already unavailable does not bump rev
        self.assertEqual(store.set_unavailable(), 0)

        payload = bridge.default_state(now_monotonic=10.0)
        payload["seq"] = 4
        payload["status"] = "Playing"
        rev = store.update_state(payload, version="2.0.0")
        payload["seq"] = 99  # verify deep copy
        self.assertEqual(rev, 1)

        snap2 = store.snapshot()
        self.assertTrue(snap2["daemon_available"])
        self.assertEqual(snap2["seq"], 4)
        self.assertEqual(snap2["status"], "Playing")
        self.assertEqual(snap2["bridge_rev"], 1)
        self.assertEqual(store.health()["version"], "2.0.0")

        rev2 = store.set_unavailable()
        self.assertEqual(rev2, 2)
        snap3 = store.snapshot()
        self.assertFalse(snap3["daemon_available"])
        self.assertEqual(snap3["status"], "NoPlayer")
        self.assertEqual(snap3["bridge_rev"], 2)

    def test_wait_for_change_modes(self) -> None:
        store = bridge.BridgeStateStore()

        # since_seq == -1 returns immediately
        imm = store.wait_for_change(since_seq=-1, timeout=1.0)
        self.assertIsNotNone(imm)
        assert imm is not None
        self.assertEqual(imm["seq"], 0)

        # timeout returns None
        self.assertIsNone(store.wait_for_change(since_rev=0, timeout=0.1))

        # daemon appearing with same seq=0 still wakes since_seq=0 waiter
        def _appear() -> None:
            time.sleep(0.05)
            st = bridge.default_state()
            st["seq"] = 0
            st["status"] = "Paused"
            store.update_state(st, version="2.0.0")

        t = threading.Thread(target=_appear, daemon=True)
        t.start()
        res = store.wait_for_change(since_seq=0, timeout=1.0)
        t.join(timeout=1.0)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res["daemon_available"])
        self.assertEqual(res["status"], "Paused")


class TestBridgeHelpers(unittest.TestCase):
    def test_host_validation(self) -> None:
        self.assertTrue(bridge.is_loopback_host("127.0.0.1"))
        self.assertTrue(bridge.is_loopback_host("localhost"))
        self.assertTrue(bridge.is_loopback_host("::1"))
        self.assertTrue(bridge.is_loopback_host("[::1]"))
        self.assertFalse(bridge.is_loopback_host("0.0.0.0"))
        self.assertFalse(bridge.is_loopback_host("192.168.1.5"))

        self.assertTrue(bridge.is_valid_host_header("127.0.0.1"))
        self.assertTrue(bridge.is_valid_host_header("127.0.0.1:41937"))
        self.assertTrue(bridge.is_valid_host_header("localhost"))
        self.assertTrue(bridge.is_valid_host_header("LOCALHOST:8080"))
        self.assertTrue(bridge.is_valid_host_header("[::1]:41937"))
        self.assertFalse(bridge.is_valid_host_header(None))
        self.assertFalse(bridge.is_valid_host_header(""))
        self.assertFalse(bridge.is_valid_host_header("evil.com"))
        self.assertFalse(bridge.is_valid_host_header("127.0.0.1.evil.com"))
        self.assertFalse(bridge.is_valid_host_header("127.0.0.1:99999"))
        self.assertFalse(bridge.is_valid_host_header("0.0.0.0:41937"))

    def test_reject_non_loopback_bind(self) -> None:
        with self.assertRaises(ValueError):
            bridge.create_bridge_server(host="0.0.0.0", port=0)

    def test_dbus_bridge_marshaling(self) -> None:
        class FakeGlib:
            def idle_add(self, fn):
                t = threading.Thread(target=fn, daemon=True)
                t.start()
                return 1

        class FakeDBusException(Exception):
            pass

        class FakeDBus:
            class exceptions:
                DBusException = FakeDBusException

        class FakeIface:
            def __init__(self) -> None:
                self.commands = []
                self.refetched = 0

            def Command(self, payload: str) -> bool:
                self.commands.append(json.loads(payload))
                return True

            def Refetch(self) -> bool:
                self.refetched += 1
                return True

        db = bridge.DbusBridge(bus=None, glib=FakeGlib(), dbus_mod=FakeDBus(), store=bridge.BridgeStateStore())
        with self.assertRaises(bridge.DaemonUnavailableError):
            db.seek(1000)

        fake_iface = FakeIface()
        db._iface = fake_iface
        self.assertTrue(db.seek(2500))
        self.assertEqual(fake_iface.commands, [{"action": "seek", "position_ms": 2500}])
        self.assertTrue(db.refetch())
        self.assertEqual(fake_iface.refetched, 1)


class TestBridgeHTTP(unittest.TestCase):
    def setUp(self) -> None:
        self.store = bridge.BridgeStateStore()
        self.seek_calls = []
        self.refetch_calls = 0
        self.seek_behavior = lambda pos: True
        self.refetch_behavior = lambda: True

        def _seek(pos: float) -> bool:
            self.seek_calls.append(pos)
            return self.seek_behavior(pos)

        def _refetch() -> bool:
            self.refetch_calls += 1
            return self.refetch_behavior()

        self.server = bridge.create_bridge_server(
            host="127.0.0.1",
            port=0,
            store=self.store,
            seek_fn=_seek,
            refetch_fn=_refetch,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)

    def _req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        try:
            hdrs = {} if headers is None else dict(headers)
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def test_health_and_state(self) -> None:
        status, hdrs, raw = self._req("GET", "/health")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", hdrs)
        health = json.loads(raw)
        self.assertEqual(
            health,
            {"ok": True, "daemon_available": False, "version": "", "seq": 0, "bridge_rev": 0},
        )

        st = bridge.default_state(now_monotonic=12.0)
        st["seq"] = 3
        st["status"] = "Playing"
        self.store.update_state(st, version="2.0.0")

        status, _, raw = self._req("GET", "/state")
        self.assertEqual(status, 200)
        snap = json.loads(raw)
        self.assertTrue(snap["daemon_available"])
        self.assertEqual(snap["seq"], 3)
        self.assertEqual(snap["bridge_rev"], 1)
        self.assertIn("bridge_monotonic", snap)

    def test_events_long_poll(self) -> None:
        status, _, raw = self._req("GET", "/events?since_seq=-1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["seq"], 0)

        status, hdrs, raw = self._req("GET", "/events?since_rev=0&timeout=0.12")
        self.assertEqual(status, 204)
        self.assertNotIn("Content-Length", hdrs)
        self.assertEqual(raw, b"")

        def _push() -> None:
            time.sleep(0.05)
            st = bridge.default_state()
            st["seq"] = 7
            self.store.update_state(st, version="2.0.0")

        t = threading.Thread(target=_push, daemon=True)
        t.start()
        status, _, raw = self._req("GET", "/events?since_rev=0&timeout=2.0")
        t.join(timeout=1.0)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["seq"], 7)

        status, _, _ = self._req("GET", "/events?since_seq=bad")
        self.assertEqual(status, 400)
        status, _, _ = self._req("GET", "/events?timeout=nan")
        self.assertEqual(status, 400)

    def test_security_rejections(self) -> None:
        # Origin header forbidden on GET and POST
        status, _, _ = self._req("GET", "/health", headers={"Origin": "http://evil.com"})
        self.assertEqual(status, 403)
        status, _, _ = self._req(
            "POST",
            "/refetch",
            headers={"Origin": "http://evil.com", "X-Lerico-Client": "plasma"},
        )
        self.assertEqual(status, 403)

        # OPTIONS forbidden
        status, _, _ = self._req("OPTIONS", "/state")
        self.assertEqual(status, 403)

        # Invalid Host header forbidden
        status, _, _ = self._req("GET", "/state", headers={"Host": "evil.com"})
        self.assertEqual(status, 403)

        # POST without X-Lerico-Client forbidden
        status, _, _ = self._req(
            "POST",
            "/seek",
            body=json.dumps({"position_ms": 1000}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)
        status, _, _ = self._req("POST", "/refetch", headers={"X-Lerico-Client": "   "})
        self.assertEqual(status, 403)

    def test_seek_and_refetch(self) -> None:
        post_hdrs = {"X-Lerico-Client": "lerico-test", "Content-Type": "application/json"}

        status, _, raw = self._req(
            "POST", "/seek", body=json.dumps({"position_ms": 12345}).encode("utf-8"), headers=post_hdrs
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(self.seek_calls, [12345])

        for bad_body in (
            b"not-json",
            json.dumps([]).encode("utf-8"),
            json.dumps({}).encode("utf-8"),
            json.dumps({"position_ms": True}).encode("utf-8"),
            json.dumps({"position_ms": "100"}).encode("utf-8"),
            json.dumps({"position_ms": -1}).encode("utf-8"),
            b'{"position_ms": NaN}',
        ):
            status, _, _ = self._req("POST", "/seek", body=bad_body, headers=post_hdrs)
            self.assertEqual(status, 400, msg=bad_body)

        def _unavailable(_pos=None):
            raise bridge.DaemonUnavailableError("down")

        self.seek_behavior = _unavailable
        status, _, raw = self._req(
            "POST", "/seek", body=json.dumps({"position_ms": 1000}).encode("utf-8"), headers=post_hdrs
        )
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw), {"ok": False, "error": "daemon_unavailable"})

        status, _, raw = self._req("POST", "/refetch", headers={"X-Lerico-Client": "lerico-test"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(self.refetch_calls, 1)

        self.refetch_behavior = _unavailable
        status, _, raw = self._req("POST", "/refetch", headers={"X-Lerico-Client": "lerico-test"})
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw), {"ok": False, "error": "daemon_unavailable"})

        status, _, _ = self._req("GET", "/unknown")
        self.assertEqual(status, 404)
        status, _, _ = self._req("GET", "/seek")
        self.assertEqual(status, 405)
        status, _, _ = self._req("POST", "/health", headers={"X-Lerico-Client": "lerico-test"})
        self.assertEqual(status, 405)

    def test_cli_client_subcommands(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = bridge.main(["ping", "--port", str(self.port)])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(buf.getvalue())["ok"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = bridge.main(["get-state", "--port", str(self.port)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["status"], "NoPlayer")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = bridge.main(["seek", "5000", "--port", str(self.port)])
        self.assertEqual(rc, 0)
        self.assertEqual(self.seek_calls[-1], 5000.0)

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = bridge.main(["refetch", "--port", str(self.port)])
        self.assertEqual(rc, 0)
        self.assertEqual(self.refetch_calls, 1)

        self.assertEqual(bridge.main(["serve", "--host", "0.0.0.0"]), 2)


if __name__ == "__main__":
    unittest.main()
