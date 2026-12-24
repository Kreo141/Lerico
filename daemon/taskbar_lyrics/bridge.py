from __future__ import annotations

import argparse
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import re
import signal
import socket
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

BUS_NAME = "org.taskbarlyrics.Daemon"
OBJECT_PATH = "/org/taskbarlyrics/Daemon"
INTERFACE_NAME = "org.taskbarlyrics.Daemon1"

DEFAULT_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 41937

_MAX_BODY_BYTES = 65536
_HOST_HEADER_RE = re.compile(
    r"^(127\.0\.0\.1|localhost|\[::1\])(?::(\d{1,5}))?$",
    re.IGNORECASE,
)


class DaemonUnavailableError(RuntimeError):
    """Raised when the Lerico D-Bus daemon is not available."""


def default_state(now_monotonic: Optional[float] = None) -> Dict[str, Any]:
    """Return the default NoPlayer state dictionary when the daemon is unavailable."""
    now = time.monotonic() if now_monotonic is None else float(now_monotonic)
    return {
        "version": 1,
        "seq": 0,
        "status": "NoPlayer",
        "player": "",
        "lyrics_status": "none",
        "provider": "",
        "word_synced": False,
        "line_index": -1,
        "line_count": 0,
        "line": None,
        "lines": [],
        "next_line": None,
        "position": 0.0,
        "anchor_monotonic": now,
        "rate": 1.0,
        "progress": 0.0,
        "offset": 0.0,
        "art_path": "",
        "accent_color": "",
        "track": {
            "artist": "",
            "title": "",
            "album": "",
            "length": 0.0,
            "art_path": "",
            "accent_color": "",
        },
    }


def is_loopback_host(host: str) -> bool:
    """Return True if host refers strictly to a loopback address."""
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    return cleaned in ("127.0.0.1", "localhost", "::1")


def is_valid_host_header(host_header: Optional[str]) -> bool:
    """Validate HTTP Host header is 127.0.0.1, localhost, or [::1] with optional valid port."""
    if not host_header:
        return False
    match = _HOST_HEADER_RE.match(host_header.strip())
    if not match:
        return False
    port_str = match.group(2)
    if port_str is not None:
        port = int(port_str)
        if port < 1 or port > 65535:
            return False
    return True


def _clamp_timeout(timeout: float) -> float:
    if not math.isfinite(timeout):
        return 25.0
    return max(0.1, min(60.0, float(timeout)))


class BridgeStateStore:
    """Thread-safe condition-backed store for daemon state mirrored over HTTP."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._rev: int = 0
        self._daemon_available: bool = False
        self._version: str = ""
        self._state: Dict[str, Any] = default_state()

    def _snapshot_locked(self) -> Dict[str, Any]:
        snap = copy.deepcopy(self._state)
        snap["daemon_available"] = self._daemon_available
        snap["bridge_monotonic"] = time.monotonic()
        snap["bridge_rev"] = self._rev
        return snap

    def update_state(
        self, state: Dict[str, Any], version: Optional[str] = None
    ) -> int:
        """Replace stored state, mark daemon available, bump rev, and notify waiters."""
        with self._cond:
            self._state = copy.deepcopy(state)
            self._daemon_available = True
            if version is not None:
                self._version = str(version)
            self._rev += 1
            rev = self._rev
            self._cond.notify_all()
            return rev

    def set_unavailable(self) -> int:
        """Reset stored state to NoPlayer and notify waiters if availability changed."""
        with self._cond:
            changed = self._daemon_available or bool(self._version)
            self._daemon_available = False
            self._version = ""
            self._state = default_state()
            if changed:
                self._rev += 1
                self._cond.notify_all()
            return self._rev

    def snapshot(self) -> Dict[str, Any]:
        """Return a deep copy of the current state with bridge metadata."""
        with self._cond:
            return self._snapshot_locked()

    def health(self) -> Dict[str, Any]:
        """Return bridge health payload."""
        with self._cond:
            raw_seq = self._state.get("seq", 0)
            seq = int(raw_seq) if isinstance(raw_seq, (int, float)) and not isinstance(raw_seq, bool) else 0
            return {
                "ok": True,
                "daemon_available": self._daemon_available,
                "version": self._version,
                "seq": seq,
                "bridge_rev": self._rev,
            }

    def wait_for_change(
        self,
        since_seq: Optional[int] = None,
        since_rev: Optional[int] = None,
        timeout: float = 25.0,
    ) -> Optional[Dict[str, Any]]:
        """Block until state advances per since_rev/since_seq or timeout expires."""
        wait_s = _clamp_timeout(timeout)
        deadline = time.monotonic() + wait_s

        with self._cond:
            initial_rev = self._rev
            initial_available = self._daemon_available

            def _changed() -> bool:
                if since_rev is not None:
                    return self._rev > since_rev
                if since_seq == -1:
                    return True
                if since_seq is not None:
                    raw_seq = self._state.get("seq", 0)
                    cur_seq = (
                        int(raw_seq)
                        if isinstance(raw_seq, (int, float)) and not isinstance(raw_seq, bool)
                        else 0
                    )
                    return cur_seq != since_seq or self._daemon_available != initial_available
                return self._rev > initial_rev

            while not _changed():
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return None
                self._cond.wait(timeout=remaining)

            return self._snapshot_locked()


class _BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        store: BridgeStateStore,
        seek_fn: Optional[Callable[[float], bool]] = None,
        refetch_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.store = store
        self.seek_fn = seek_fn
        self.refetch_fn = refetch_fn
        super().__init__(server_address, handler_cls)


class _BridgeHTTPServerV6(_BridgeHTTPServer):
    address_family = socket.AF_INET6


class _BridgeRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _BridgeHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.debug("bridge http %s - " + format, self.address_string(), *args)

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status != 204:
            self.send_header("Content-Length", "0")
        self.end_headers()

    def _security_ok(self, *, is_post: bool = False) -> bool:
        if self.headers.get("Origin") is not None:
            self._send_json(403, {"ok": False, "error": "origin_forbidden"})
            return False
        if not is_valid_host_header(self.headers.get("Host")):
            self._send_json(403, {"ok": False, "error": "invalid_host"})
            return False
        if is_post:
            client_hdr = self.headers.get("X-Lerico-Client", "").strip()
            if not client_hdr:
                self._send_json(403, {"ok": False, "error": "missing_client_header"})
                return False
        return True

    def _read_body(self) -> Optional[bytes]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return b""
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid_content_length"})
            return None
        if length < 0 or length > _MAX_BODY_BYTES:
            self._send_json(400, {"ok": False, "error": "invalid_content_length"})
            return None
        return self.rfile.read(length) if length > 0 else b""

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_json(403, {"ok": False, "error": "options_forbidden"})

    def do_GET(self) -> None:  # noqa: N802
        if not self._security_ok(is_post=False):
            return

        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self._send_json(200, self.server.store.health())
            return

        if path == "/state":
            self._send_json(200, self.server.store.snapshot())
            return

        if path == "/events":
            qs = parse_qs(parsed.query, keep_blank_values=False)
            since_seq: Optional[int] = None
            since_rev: Optional[int] = None
            timeout = 25.0
            try:
                if "since_seq" in qs:
                    since_seq = int(qs["since_seq"][-1])
                if "since_rev" in qs:
                    since_rev = int(qs["since_rev"][-1])
                if "timeout" in qs:
                    timeout = float(qs["timeout"][-1])
                    if not math.isfinite(timeout):
                        raise ValueError("non-finite timeout")
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid_query"})
                return

            updated = self.server.store.wait_for_change(
                since_seq=since_seq,
                since_rev=since_rev,
                timeout=timeout,
            )
            if updated is None:
                self._send_empty(204)
            else:
                self._send_json(200, updated)
            return

        if path in ("/seek", "/refetch"):
            self._send_json(405, {"ok": False, "error": "method_not_allowed"})
            return

        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._security_ok(is_post=True):
            return

        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/seek":
            body = self._read_body()
            if body is None:
                return
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return
            if not isinstance(payload, dict) or "position_ms" not in payload:
                self._send_json(400, {"ok": False, "error": "missing_position_ms"})
                return
            raw_pos = payload["position_ms"]
            if (
                isinstance(raw_pos, bool)
                or not isinstance(raw_pos, (int, float))
                or not math.isfinite(raw_pos)
                or raw_pos < 0
            ):
                self._send_json(400, {"ok": False, "error": "invalid_position_ms"})
                return

            pos_ms = raw_pos if isinstance(raw_pos, int) else float(raw_pos)
            if self.server.seek_fn is None:
                self._send_json(503, {"ok": False, "error": "daemon_unavailable"})
                return
            try:
                ok = bool(self.server.seek_fn(pos_ms))
            except (DaemonUnavailableError, TimeoutError):
                self._send_json(503, {"ok": False, "error": "daemon_unavailable"})
                return
            self._send_json(200, {"ok": ok})
            return

        if path == "/refetch":
            body = self._read_body()
            if body is None:
                return
            if self.server.refetch_fn is None:
                self._send_json(503, {"ok": False, "error": "daemon_unavailable"})
                return
            try:
                ok = bool(self.server.refetch_fn())
            except (DaemonUnavailableError, TimeoutError):
                self._send_json(503, {"ok": False, "error": "daemon_unavailable"})
                return
            self._send_json(200, {"ok": ok})
            return

        if path in ("/health", "/state", "/events"):
            self._send_json(405, {"ok": False, "error": "method_not_allowed"})
            return

        self._send_json(404, {"ok": False, "error": "not_found"})


def create_bridge_server(
    host: str = DEFAULT_BRIDGE_HOST,
    port: int = DEFAULT_BRIDGE_PORT,
    store: Optional[BridgeStateStore] = None,
    seek_fn: Optional[Callable[[float], bool]] = None,
    refetch_fn: Optional[Callable[[], bool]] = None,
) -> _BridgeHTTPServer:
    """Create a loopback-only ThreadingHTTPServer exposing the Lerico bridge API."""
    if not is_loopback_host(host):
        raise ValueError(f"Bridge must bind to a loopback host, got {host!r}")
    actual_store = BridgeStateStore() if store is None else store
    server_cls = _BridgeHTTPServerV6 if ":" in host else _BridgeHTTPServer
    bind_host = host.strip()
    if bind_host.startswith("[") and bind_host.endswith("]"):
        bind_host = bind_host[1:-1]
    return server_cls(
        (bind_host, int(port)),
        _BridgeRequestHandler,
        store=actual_store,
        seek_fn=seek_fn,
        refetch_fn=refetch_fn,
    )


class DbusBridge:
    """Mirrors org.taskbarlyrics.Daemon1 signals and marshals calls onto a GLib main loop."""

    def __init__(self, bus: Any, glib: Any, dbus_mod: Any, store: BridgeStateStore) -> None:
        self._bus = bus
        self._glib = glib
        self._dbus = dbus_mod
        self._store = store
        self._iface: Any = None
        self._matches: list[Any] = []

    def start(self) -> None:
        self._matches.append(
            self._bus.add_signal_receiver(
                self._on_state_changed,
                signal_name="StateChanged",
                dbus_interface=INTERFACE_NAME,
                bus_name=BUS_NAME,
                path=OBJECT_PATH,
            )
        )
        self._matches.append(
            self._bus.add_signal_receiver(
                self._on_name_owner_changed,
                signal_name="NameOwnerChanged",
                dbus_interface="org.freedesktop.DBus",
                arg0=BUS_NAME,
            )
        )
        try:
            has_owner = bool(self._bus.name_has_owner(BUS_NAME))
        except self._dbus.exceptions.DBusException:
            has_owner = False
        if has_owner:
            self._attach_and_sync()
        else:
            self._store.set_unavailable()

    def stop(self) -> None:
        for match in self._matches:
            try:
                match.remove()
            except Exception:
                pass
        self._matches.clear()
        self._iface = None

    def _attach_and_sync(self) -> None:
        try:
            proxy = self._bus.get_object(BUS_NAME, OBJECT_PATH, introspect=False)
            iface = self._dbus.Interface(proxy, INTERFACE_NAME)
            version = str(iface.Ping())
            raw_state = str(iface.GetState())
            state = json.loads(raw_state)
            if not isinstance(state, dict):
                raise ValueError("GetState did not return a JSON object")
            self._iface = iface
            self._store.update_state(state, version=version)
        except Exception as exc:
            logger.debug("Daemon unavailable during sync: %s", exc)
            self._handle_disconnect()

    def _handle_disconnect(self) -> None:
        self._iface = None
        self._store.set_unavailable()

    def _on_name_owner_changed(self, _name: str, _old_owner: str, new_owner: str) -> None:
        if str(new_owner):
            self._attach_and_sync()
        else:
            self._handle_disconnect()

    def _on_state_changed(self, state_json: str) -> None:
        try:
            state = json.loads(str(state_json))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring malformed StateChanged JSON: %s", exc)
            return
        if isinstance(state, dict):
            self._store.update_state(state)

    def _call_on_loop(self, fn: Callable[[], Any], timeout: float = 5.0) -> Any:
        done = threading.Event()
        outcome: Dict[str, Any] = {}

        def _invoke() -> bool:
            try:
                outcome["value"] = fn()
            except Exception as exc:
                outcome["error"] = exc
            finally:
                done.set()
            return False

        self._glib.idle_add(_invoke)
        if not done.wait(timeout=timeout):
            raise TimeoutError("Timed out waiting for GLib main loop")
        if "error" in outcome:
            raise outcome["error"]
        return outcome.get("value")

    def seek(self, position_ms: float) -> bool:
        def _do_seek() -> bool:
            if self._iface is None:
                raise DaemonUnavailableError("daemon_unavailable")
            payload = json.dumps({"action": "seek", "position_ms": position_ms})
            try:
                return bool(self._iface.Command(payload))
            except self._dbus.exceptions.DBusException as exc:
                logger.warning("Seek failed over D-Bus: %s", exc)
                self._handle_disconnect()
                raise DaemonUnavailableError("daemon_unavailable") from exc

        return bool(self._call_on_loop(_do_seek, timeout=5.0))

    def refetch(self) -> bool:
        def _do_refetch() -> bool:
            if self._iface is None:
                raise DaemonUnavailableError("daemon_unavailable")
            try:
                return bool(self._iface.Refetch())
            except self._dbus.exceptions.DBusException as exc:
                logger.warning("Refetch failed over D-Bus: %s", exc)
                self._handle_disconnect()
                raise DaemonUnavailableError("daemon_unavailable") from exc

        return bool(self._call_on_loop(_do_refetch, timeout=5.0))


def _format_base_url(host: str, port: int) -> str:
    clean = host.strip()
    if ":" in clean and not (clean.startswith("[") and clean.endswith("]")):
        clean = f"[{clean}]"
    return f"http://{clean}:{int(port)}"


def _http_cli_request(
    host: str,
    port: int,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
) -> int:
    url = f"{_format_base_url(host, port)}{path}"
    headers: Dict[str, str] = {}
    data: Optional[bytes] = None
    if method == "POST":
        headers["X-Lerico-Client"] = "lerico-cli"
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload or {}).encode("utf-8")

    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10.0) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if body:
                print(body)
            return 0
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if body:
            print(body, file=sys.stderr)
        else:
            print(f"HTTP {exc.code}: {exc.reason}", file=sys.stderr)
        return 1
    except URLError as exc:
        print(f"Bridge connection failed: {exc.reason}", file=sys.stderr)
        return 1


def _run_serve(host: str, port: int, verbose: bool) -> int:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    if not is_loopback_host(host):
        logger.error("Bridge must bind to a loopback host, got %r", host)
        return 2

    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    store = BridgeStateStore()
    bridge = DbusBridge(bus=bus, glib=GLib, dbus_mod=dbus, store=store)

    server = create_bridge_server(
        host=host,
        port=port,
        store=store,
        seek_fn=bridge.seek,
        refetch_fn=bridge.refetch,
    )
    server_thread = threading.Thread(
        target=server.serve_forever,
        name="lerico-bridge-http",
        daemon=True,
    )

    loop = GLib.MainLoop()

    def _shutdown(_signum: int = 0) -> bool:
        if loop.is_running():
            loop.quit()
        return GLib.SOURCE_REMOVE

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _shutdown, signal.SIGINT)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _shutdown, signal.SIGTERM)

    bridge.start()
    server_thread.start()
    actual_host, actual_port = server.server_address[:2]
    logger.info("Lerico bridge listening on %s", _format_base_url(str(actual_host), int(actual_port)))

    try:
        loop.run()
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2.0)
        bridge.stop()

    return 0


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--host",
        default=DEFAULT_BRIDGE_HOST,
        help=f"Loopback host to bind/connect (default: {DEFAULT_BRIDGE_HOST})",
    )
    common.add_argument(
        "--port",
        type=int,
        default=DEFAULT_BRIDGE_PORT,
        help=f"TCP port to bind/connect (default: {DEFAULT_BRIDGE_PORT})",
    )

    parser = argparse.ArgumentParser(
        prog="taskbar_lyrics.bridge",
        description="Localhost HTTP-to-D-Bus bridge for Lerico",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", parents=[common], help="Run the HTTP-to-D-Bus bridge server")
    serve_p.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub.add_parser("get-state", parents=[common], help="Fetch current state JSON from bridge")

    seek_p = sub.add_parser("seek", parents=[common], help="Seek active player via bridge")
    seek_p.add_argument("position_ms", type=float, help="Target position in milliseconds")

    sub.add_parser("refetch", parents=[common], help="Request lyrics refetch via bridge")
    sub.add_parser("ping", parents=[common], help="Query bridge /health endpoint")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "serve":
        return _run_serve(args.host, args.port, args.verbose)
    if args.command == "get-state":
        return _http_cli_request(args.host, args.port, "GET", "/state")
    if args.command == "seek":
        if not math.isfinite(args.position_ms) or args.position_ms < 0:
            print("position_ms must be a finite non-negative number", file=sys.stderr)
            return 2
        return _http_cli_request(
            args.host,
            args.port,
            "POST",
            "/seek",
            payload={"position_ms": args.position_ms},
        )
    if args.command == "refetch":
        return _http_cli_request(args.host, args.port, "POST", "/refetch")
    if args.command == "ping":
        return _http_cli_request(args.host, args.port, "GET", "/health")
    return 2


if __name__ == "__main__":
    sys.exit(main())
