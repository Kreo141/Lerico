from __future__ import annotations

import argparse
import json
import math
import signal
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .highlight import (
    build_pango_markup,
    clamp,
    effective_position,
    focus_colors,
    format_time,
)

FOCUS_BUS_NAME = "org.taskbarlyrics.FocusWindow"
FOCUS_OBJECT_PATH = "/org/taskbarlyrics/FocusWindow"
FOCUS_INTERFACE_NAME = "org.taskbarlyrics.FocusWindow"

MANUAL_SCROLL_RESUME_MS = 3000
TICK_INTERVAL_MS = 33
DEFAULT_WIDTH = 380
DEFAULT_HEIGHT = 440
DEFAULT_SUNG_COLOR = "rgb(255,255,255)"
DEFAULT_UNSUNG_COLOR = "rgba(255,255,255,0.45)"


def build_focus_css(accent_hex: str, tint: bool, base_rgb: str) -> str:
    """Build GTK3 CSS styling for the standalone Focus companion window."""
    accent = accent_hex if (tint and accent_hex) else "#f9f7f4"
    header_end = accent_hex if (tint and accent_hex) else "#885f55"
    pin_fg = f"rgb({base_rgb})" if tint else "#142631"
    return f"""
window.lerico-focus-window {{
    background-color: rgba({base_rgb}, 0.98);
    color: #f9f7f4;
}}
.lerico-focus-card {{
    background-color: rgba({base_rgb}, 0.98);
    color: #f9f7f4;
}}
.lerico-focus-header {{
    background-image: linear-gradient(90deg, #233747, {header_end});
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}}
.lerico-focus-shade {{
    background-image: linear-gradient(90deg, rgba(8, 23, 36, 0.88), rgba(8, 23, 36, 0.35));
}}
.lerico-focus-blend {{
    background-image: linear-gradient(180deg, rgba({base_rgb}, 0.0), rgba({base_rgb}, 0.98));
}}
.lerico-focus-title {{
    font-size: 20px;
    font-weight: bold;
    color: #ffffff;
}}
.lerico-focus-artist {{
    font-size: 13px;
    color: rgba(255, 255, 255, 0.88);
}}
.lerico-focus-icon-btn {{
    min-width: 30px;
    min-height: 30px;
    padding: 0;
    border: none;
    border-radius: 15px;
    background-image: none;
    background-color: rgba(12, 25, 44, 0.64);
    color: #ffffff;
    box-shadow: none;
}}
.lerico-focus-icon-btn:hover,
.lerico-focus-icon-btn:focus {{
    background-color: rgba(12, 25, 44, 0.90);
}}
.lerico-focus-pin-active {{
    background-color: {accent};
    color: {pin_fg};
}}
.lerico-focus-pin-active:hover,
.lerico-focus-pin-active:focus {{
    background-color: {accent};
    color: {pin_fg};
}}
.lerico-focus-clock {{
    font-size: 12px;
    color: #f9f7f4;
}}
.lerico-focus-seek trough {{
    min-height: 4px;
    border-radius: 2px;
    border: none;
    background-color: rgba(255, 255, 255, 0.25);
}}
.lerico-focus-seek highlight {{
    min-height: 4px;
    border-radius: 2px;
    border: none;
    background-color: {accent};
}}
.lerico-focus-seek slider {{
    min-width: 10px;
    min-height: 10px;
    margin: -3px;
    border: none;
    border-radius: 5px;
    background-image: none;
    background-color: #f9f7f4;
    box-shadow: none;
}}
.lerico-focus-list {{
    background-color: transparent;
}}
.lerico-focus-row {{
    padding: 10px 14px;
    border-radius: 9px;
    background-color: transparent;
    border: none;
}}
.lerico-focus-row:hover,
.lerico-focus-row:selected {{
    background-color: rgba(255, 255, 255, 0.08);
}}
.lerico-focus-row-past {{
    font-size: 16px;
    font-weight: normal;
    color: rgba(249, 247, 244, 0.57);
}}
.lerico-focus-row-upcoming {{
    font-size: 16px;
    font-weight: normal;
    color: rgba(249, 247, 244, 0.72);
}}
.lerico-focus-row-active {{
    font-size: 20px;
    font-weight: bold;
    color: #f9f7f4;
}}
.lerico-focus-timecode {{
    font-size: 11px;
    font-weight: normal;
    color: rgba(249, 247, 244, 0.58);
}}
.lerico-focus-follow {{
    padding: 7px 15px;
    border-radius: 18px;
    border: none;
    background-image: none;
    background-color: #f9f7f4;
    color: #142631;
    font-size: 12px;
    font-weight: bold;
    box-shadow: 0 3px 12px rgba(0, 0, 0, 0.25);
}}
.lerico-focus-follow:hover {{
    background-color: #e1e9f0;
}}
.lerico-focus-empty {{
    font-size: 15px;
    font-weight: bold;
    color: rgba(255, 255, 255, 0.78);
}}
.lerico-focus-empty-sub {{
    font-size: 13px;
    color: rgba(255, 255, 255, 0.52);
}}
""".strip() + "\n"


def compute_drag_seek_ms(fraction: float, length_s: float, offset_s: float) -> int:
    """Compute target seek position in milliseconds with lyric offset compensation."""
    if not isinstance(length_s, (int, float)) or not math.isfinite(length_s) or length_s <= 0.0:
        return 0
    frac_val = float(fraction) if (isinstance(fraction, (int, float)) and math.isfinite(fraction)) else 0.0
    off_val = float(offset_s) if (isinstance(offset_s, (int, float)) and math.isfinite(offset_s)) else 0.0
    pos_s = clamp(frac_val, 0.0, 1.0) * float(length_s)
    return max(0, int(round((pos_s + off_val) * 1000.0)))


def build_track_key(state: Optional[Dict[str, Any]]) -> Tuple[str, str, str, str, float]:
    """Build a comparable track identity key from daemon state."""
    if not isinstance(state, dict):
        return ("", "", "", "", 0.0)
    player = str(state.get("player") or "")
    track = state.get("track")
    if not isinstance(track, dict):
        return (player, "", "", "", 0.0)
    artist = str(track.get("artist") or "")
    title = str(track.get("title") or "")
    album = str(track.get("album") or "")
    raw_len = track.get("length", 0.0)
    try:
        length = float(raw_len)
    except (TypeError, ValueError):
        length = 0.0
    if not math.isfinite(length) or length < 0.0:
        length = 0.0
    return (player, artist, title, album, round(length, 3))


def should_accept_drag_seek(
    drag_track_key: Any,
    current_track_key: Any,
    length_s: float,
) -> bool:
    """Return True only when a drag release still targets the same track with positive duration."""
    if not drag_track_key:
        return False
    if isinstance(drag_track_key, tuple) and not any(drag_track_key):
        return False
    if drag_track_key != current_track_key:
        return False
    if not isinstance(length_s, (int, float)) or not math.isfinite(length_s) or length_s <= 0.0:
        return False
    return True


def _gtk_install_hint() -> str:
    try:
        from .distro import check_dependencies, detect_distro

        info = detect_distro()
        deps = check_dependencies(["waybar", "xfce"])
        cmd = deps.get("install_command") if isinstance(deps, dict) else ""
        if cmd:
            return f"Install GTK 3 bindings on {info.name}:\n  {cmd}"
        pkg_map = {
            "apt": "sudo apt install -y python3-gi gir1.2-gtk-3.0",
            "dnf": "sudo dnf install -y python3-gobject gtk3",
            "pacman": "sudo pacman -S --needed python-gobject gtk3",
            "zypper": "sudo zypper install python3-gobject typelib-1_0-Gtk-3_0",
        }
        fallback = pkg_map.get(info.pkg_manager)
        if fallback:
            return f"Install GTK 3 bindings on {info.name}:\n  {fallback}"
    except Exception:
        pass
    return (
        "Install PyGObject GTK 3 bindings for your distro:\n"
        "  Debian/Ubuntu/Mint: sudo apt install -y python3-gi gir1.2-gtk-3.0\n"
        "  Fedora:             sudo dnf install -y python3-gobject gtk3\n"
        "  Arch:               sudo pacman -S --needed python-gobject gtk3\n"
        "  openSUSE:           sudo zypper install python3-gobject typelib-1_0-Gtk-3_0"
    )


def _send_remote_action(bus: Any, action: str) -> bool:
    import dbus

    method_map = {
        "toggle": "Toggle",
        "show": "Show",
        "hide": "Hide",
        "close": "Close",
    }
    method_name = method_map.get(action, "Toggle")
    try:
        obj = bus.get_object(FOCUS_BUS_NAME, FOCUS_OBJECT_PATH, introspect=False)
        iface = dbus.Interface(obj, FOCUS_INTERFACE_NAME)
        getattr(iface, method_name)()
        return True
    except dbus.exceptions.DBusException:
        return False


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lerico-focus",
        description="Standalone GTK3 Focus lyrics companion window for Lerico.",
    )
    action_group = parser.add_mutually_exclusive_group()
    action_group.add_argument("--toggle", action="store_true", help="Toggle Focus window (default).")
    action_group.add_argument("--show", action="store_true", help="Show and present Focus window.")
    action_group.add_argument("--hide", action="store_true", help="Hide Focus window.")
    action_group.add_argument("--close", action="store_true", help="Close and exit Focus window.")

    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH, help=f"Window width (default: {DEFAULT_WIDTH}).")
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help=f"Window height (default: {DEFAULT_HEIGHT}).")
    parser.add_argument("--no-accent-tint", dest="accent_tint", action="store_false", default=True, help="Disable album accent tinting.")
    parser.add_argument("--sung-color", default=DEFAULT_SUNG_COLOR, help="Sung text color.")
    parser.add_argument("--unsung-color", default=DEFAULT_UNSUNG_COLOR, help="Unsung text color.")
    return parser.parse_args(argv)


def _run_focus_app(args: argparse.Namespace, action: str) -> int:
    try:
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        import dbus.service
    except ImportError as exc:
        sys.stderr.write(f"ERROR: dbus-python is required for lerico-focus: {exc}\n")
        return 1

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()

    if bus.name_has_owner(FOCUS_BUS_NAME):
        _send_remote_action(bus, action)
        return 0

    if action in ("hide", "close"):
        return 0

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        sys.stderr.write(f"ERROR: GTK 3.0 is not available ({exc}).\n{_gtk_install_hint()}\n")
        return 1

    from .ipc import BUS_NAME, INTERFACE_NAME, OBJECT_PATH

    try:
        bus_name_obj = dbus.service.BusName(FOCUS_BUS_NAME, bus=bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        _send_remote_action(bus, action)
        return 0

    class FocusDbusService(dbus.service.Object):
        def __init__(self, name_obj: Any, app: Any) -> None:
            super().__init__(name_obj, FOCUS_OBJECT_PATH)
            self._app = app

        @dbus.service.method(FOCUS_INTERFACE_NAME, in_signature="", out_signature="b")
        def Toggle(self) -> bool:
            return bool(self._app.toggle_window())

        @dbus.service.method(FOCUS_INTERFACE_NAME, in_signature="", out_signature="b")
        def Show(self) -> bool:
            return bool(self._app.show_window())

        @dbus.service.method(FOCUS_INTERFACE_NAME, in_signature="", out_signature="b")
        def Hide(self) -> bool:
            return bool(self._app.hide_window())

        @dbus.service.method(FOCUS_INTERFACE_NAME, in_signature="", out_signature="b")
        def Close(self) -> bool:
            return bool(self._app.close_window())

    class FocusWindowApp:
        def __init__(self) -> None:
            self._width = max(280, int(args.width))
            self._height = max(260, int(args.height))
            self._accent_tint = bool(args.accent_tint)
            self._sung_color = str(args.sung_color)
            self._unsung_color = str(args.unsung_color)

            self._destroyed = False
            self._pinned = False
            self._dragging = False
            self._drag_track_key: Optional[Tuple[str, str, str, str, float]] = None
            self._updating_scale = False
            self._manual_scroll_paused = False
            self._manual_scroll_timer_id = 0
            self._tick_timer_id = 0
            self._scroll_idle_id = 0

            self._daemon_available = False
            self._state: Optional[Dict[str, Any]] = None
            self._current_track_key = build_track_key(None)
            self._structure_key: Optional[Tuple[Any, ...]] = None
            self._active_row_index = -1
            self._last_art_path = ""
            self._last_accent_key: Optional[Tuple[str, bool]] = None
            self._last_quant: Optional[int] = None
            self._length_s = 0.0
            self._offset_s = 0.0
            self._colors = focus_colors("", self._accent_tint, self._sung_color, self._unsung_color)
            self._rows: List[Tuple[Gtk.ListBoxRow, Gtk.Label, Gtk.Label, float, str]] = []
            self._signal_matches: List[Any] = []

            self._css_provider = Gtk.CssProvider()
            screen = Gdk.Screen.get_default()
            if screen is not None:
                Gtk.StyleContext.add_provider_for_screen(
                    screen,
                    self._css_provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )

            self._window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
            self._window.set_title("Lerico — Focus")
            self._window.set_default_size(self._width, self._height)
            self._window.set_size_request(280, 260)
            self._window.set_role("lerico-focus")
            self._window.get_style_context().add_class("lerico-focus-window")
            self._window.connect("key-press-event", self._on_key_press)
            self._window.connect("delete-event", self._on_delete_event)
            self._window.connect("destroy", self._on_destroy)

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            root.get_style_context().add_class("lerico-focus-card")
            self._window.add(root)

            # Header overlay: art + dark shade + bottom blend + foreground controls.
            header_overlay = Gtk.Overlay()
            header_overlay.get_style_context().add_class("lerico-focus-header")
            header_overlay.set_size_request(-1, 132)
            root.pack_start(header_overlay, False, False, 0)

            self._art_image = Gtk.Image()
            self._art_image.set_halign(Gtk.Align.FILL)
            self._art_image.set_valign(Gtk.Align.FILL)
            header_overlay.add(self._art_image)

            shade = Gtk.Box()
            shade.get_style_context().add_class("lerico-focus-shade")
            header_overlay.add_overlay(shade)

            blend = Gtk.Box()
            blend.get_style_context().add_class("lerico-focus-blend")
            blend.set_valign(Gtk.Align.END)
            blend.set_size_request(-1, 64)
            header_overlay.add_overlay(blend)

            header_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            header_content.set_margin_top(14)
            header_content.set_margin_bottom(8)
            header_content.set_margin_start(18)
            header_content.set_margin_end(16)
            header_overlay.add_overlay(header_content)

            top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            header_content.pack_start(top_row, False, False, 0)

            meta_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            self._title_label = Gtk.Label(label="Lerico")
            self._title_label.set_xalign(0.0)
            self._title_label.set_ellipsize(Pango.EllipsizeMode.END)
            self._title_label.get_style_context().add_class("lerico-focus-title")
            self._artist_label = Gtk.Label(label="Waiting for player")
            self._artist_label.set_xalign(0.0)
            self._artist_label.set_ellipsize(Pango.EllipsizeMode.END)
            self._artist_label.get_style_context().add_class("lerico-focus-artist")
            meta_box.pack_start(self._title_label, False, False, 0)
            meta_box.pack_start(self._artist_label, False, False, 0)
            top_row.pack_start(meta_box, True, True, 0)

            btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            btn_box.set_valign(Gtk.Align.START)
            top_row.pack_end(btn_box, False, False, 0)

            self._pin_btn = Gtk.Button.new_from_icon_name("view-pin-symbolic", Gtk.IconSize.BUTTON)
            self._pin_btn.set_tooltip_text("Keep window above")
            self._pin_btn.get_style_context().add_class("lerico-focus-icon-btn")
            self._pin_btn.connect("clicked", lambda _b: self._set_pinned(not self._pinned))
            btn_box.pack_start(self._pin_btn, False, False, 0)

            self._refetch_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
            self._refetch_btn.set_tooltip_text("Refetch lyrics")
            self._refetch_btn.get_style_context().add_class("lerico-focus-icon-btn")
            self._refetch_btn.connect("clicked", lambda _b: self._call_refetch())
            btn_box.pack_start(self._refetch_btn, False, False, 0)

            self._close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
            self._close_btn.set_tooltip_text("Close Focus window")
            self._close_btn.get_style_context().add_class("lerico-focus-icon-btn")
            self._close_btn.connect("clicked", lambda _b: self.close_window())
            btn_box.pack_start(self._close_btn, False, False, 0)

            clock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            header_content.pack_end(clock_row, False, False, 0)

            self._elapsed_label = Gtk.Label(label="0:00")
            self._elapsed_label.get_style_context().add_class("lerico-focus-clock")
            self._duration_label = Gtk.Label(label="0:00")
            self._duration_label.get_style_context().add_class("lerico-focus-clock")

            self._scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.001)
            self._scale.set_draw_value(False)
            self._scale.set_sensitive(False)
            self._scale.get_style_context().add_class("lerico-focus-seek")
            self._scale.connect("button-press-event", self._on_scale_press)
            self._scale.connect("button-release-event", self._on_scale_release)
            self._scale.connect("value-changed", self._on_scale_changed)
            self._scale.connect("grab-broken-event", self._on_scale_grab_broken)

            clock_row.pack_start(self._elapsed_label, False, False, 0)
            clock_row.pack_start(self._scale, True, True, 0)
            clock_row.pack_end(self._duration_label, False, False, 0)

            # Scrollable lyrics viewport + floating "Now singing" pill button.
            viewport_overlay = Gtk.Overlay()
            root.pack_start(viewport_overlay, True, True, 0)

            self._scrolled = Gtk.ScrolledWindow()
            self._scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            self._scrolled.connect("scroll-event", self._on_user_scroll)
            viewport_overlay.add(self._scrolled)

            self._list_box = Gtk.ListBox()
            self._list_box.set_selection_mode(Gtk.SelectionMode.NONE)
            self._list_box.get_style_context().add_class("lerico-focus-list")
            self._list_box.connect("row-activated", self._on_row_activated)
            self._scrolled.add(self._list_box)

            self._follow_btn = Gtk.Button(label="Now singing")
            self._follow_btn.get_style_context().add_class("lerico-focus-follow")
            self._follow_btn.set_halign(Gtk.Align.CENTER)
            self._follow_btn.set_valign(Gtk.Align.END)
            self._follow_btn.set_margin_bottom(14)
            self._follow_btn.set_no_show_all(True)
            self._follow_btn.connect("clicked", lambda _b: self._resume_following())
            viewport_overlay.add_overlay(self._follow_btn)

            self._apply_theme("")
            self._connect_dbus()
            self._refresh_from_daemon()

        def _connect_dbus(self) -> None:
            m1 = bus.add_signal_receiver(
                self._on_state_changed,
                signal_name="StateChanged",
                dbus_interface=INTERFACE_NAME,
                bus_name=BUS_NAME,
                path=OBJECT_PATH,
            )
            m2 = bus.add_signal_receiver(
                self._on_name_owner_changed,
                signal_name="NameOwnerChanged",
                dbus_interface="org.freedesktop.DBus",
                bus_name="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                arg0=BUS_NAME,
            )
            self._signal_matches.extend([m1, m2])

        def _refresh_from_daemon(self) -> None:
            from .waybar import _fetch_daemon_state

            state, available = _fetch_daemon_state(bus)
            self._daemon_available = available
            self.apply_state(state if available else None)

        def _apply_theme(self, accent_color: str) -> None:
            key = (accent_color, self._accent_tint)
            if key == self._last_accent_key:
                return
            self._last_accent_key = key
            self._colors = focus_colors(
                accent_color,
                self._accent_tint,
                self._sung_color,
                self._unsung_color,
            )
            css = build_focus_css(self._colors["accent"], self._accent_tint, self._colors["base"])
            self._css_provider.load_from_data(css.encode("utf-8"))

        def _set_pinned(self, pinned: bool) -> None:
            self._pinned = bool(pinned)
            self._window.set_keep_above(self._pinned)
            ctx = self._pin_btn.get_style_context()
            if self._pinned:
                ctx.add_class("lerico-focus-pin-active")
            else:
                ctx.remove_class("lerico-focus-pin-active")

        def _call_seek_ms(self, position_ms: int) -> None:
            try:
                obj = bus.get_object(BUS_NAME, OBJECT_PATH, introspect=False)
                iface = dbus.Interface(obj, INTERFACE_NAME)
                payload = json.dumps({"action": "seek", "position_ms": int(max(0, position_ms))})
                iface.Command(payload)
            except dbus.exceptions.DBusException:
                pass

        def _call_refetch(self) -> None:
            try:
                obj = bus.get_object(BUS_NAME, OBJECT_PATH, introspect=False)
                iface = dbus.Interface(obj, INTERFACE_NAME)
                iface.Refetch()
            except dbus.exceptions.DBusException:
                pass

        def _on_state_changed(self, state_json: Any) -> None:
            if self._destroyed:
                return
            try:
                parsed = json.loads(str(state_json))
            except (TypeError, ValueError, json.JSONDecodeError):
                return
            if not isinstance(parsed, dict):
                return
            self._daemon_available = True
            self.apply_state(parsed)

        def _on_name_owner_changed(self, name: Any, _old: Any, new_owner: Any) -> None:
            if self._destroyed or str(name) != BUS_NAME:
                return
            if str(new_owner):
                self._refresh_from_daemon()
            else:
                self._daemon_available = False
                self.apply_state(None)

        def _on_scale_press(self, _widget: Any, _event: Any) -> bool:
            if self._length_s > 0.0:
                self._dragging = True
                self._drag_track_key = self._current_track_key
            return False

        def _on_scale_release(self, _widget: Any, _event: Any) -> bool:
            if not self._dragging:
                return False
            self._dragging = False
            drag_key = self._drag_track_key
            self._drag_track_key = None
            if should_accept_drag_seek(drag_key, self._current_track_key, self._length_s):
                target_ms = compute_drag_seek_ms(self._scale.get_value(), self._length_s, self._offset_s)
                self._call_seek_ms(target_ms)
                self._resume_following()
            return False

        def _on_scale_grab_broken(self, _widget: Any, _event: Any) -> bool:
            self._dragging = False
            self._drag_track_key = None
            return False

        def _on_scale_changed(self, _widget: Any) -> None:
            if self._updating_scale or self._length_s <= 0.0:
                return
            frac = clamp(self._scale.get_value(), 0.0, 1.0)
            if self._dragging:
                self._elapsed_label.set_text(format_time(frac * self._length_s))
            else:
                target_ms = compute_drag_seek_ms(frac, self._length_s, self._offset_s)
                self._call_seek_ms(target_ms)
                self._resume_following()

        def _on_row_activated(self, _listbox: Any, row: Any) -> None:
            for item_row, _label, _ts, start_s, _raw in self._rows:
                if item_row is row:
                    self._call_seek_ms(int(round(max(0.0, start_s) * 1000.0)))
                    self._resume_following()
                    return

        def _on_user_scroll(self, _widget: Any, _event: Any) -> bool:
            self._manual_scroll_paused = True
            self._follow_btn.show()
            self._clear_manual_scroll_timer()
            self._manual_scroll_timer_id = GLib.timeout_add(
                MANUAL_SCROLL_RESUME_MS,
                self._on_manual_scroll_timeout,
            )
            return False

        def _on_manual_scroll_timeout(self) -> bool:
            self._manual_scroll_timer_id = 0
            if not self._destroyed:
                self._resume_following()
            return False

        def _resume_following(self) -> None:
            self._clear_manual_scroll_timer()
            self._manual_scroll_paused = False
            self._follow_btn.hide()
            self._schedule_scroll_to_active()

        def _clear_manual_scroll_timer(self) -> None:
            if self._manual_scroll_timer_id > 0:
                GLib.source_remove(self._manual_scroll_timer_id)
                self._manual_scroll_timer_id = 0

        def _clear_tick_timer(self) -> None:
            if self._tick_timer_id > 0:
                GLib.source_remove(self._tick_timer_id)
                self._tick_timer_id = 0

        def _clear_scroll_idle(self) -> None:
            if self._scroll_idle_id > 0:
                GLib.source_remove(self._scroll_idle_id)
                self._scroll_idle_id = 0

        def _sync_tick_timer(self) -> None:
            should_run = (
                not self._destroyed
                and self._window.get_visible()
                and self._daemon_available
                and isinstance(self._state, dict)
                and self._state.get("status") == "Playing"
                and self._state.get("lyrics_status") == "found"
            )
            if should_run:
                if self._tick_timer_id == 0:
                    self._tick_timer_id = GLib.timeout_add(TICK_INTERVAL_MS, self._on_tick)
            else:
                self._clear_tick_timer()

        def _on_tick(self) -> bool:
            if self._destroyed or not self._window.get_visible():
                self._tick_timer_id = 0
                return False
            self._update_progress(time.monotonic())
            return True

        def _load_art(self, art_path: str) -> None:
            if art_path == self._last_art_path:
                return
            self._last_art_path = art_path
            if not art_path:
                self._art_image.clear()
                return
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(art_path, self._width, 160, True)
                self._art_image.set_from_pixbuf(pixbuf)
            except Exception:
                self._art_image.clear()

        def _rebuild_empty_state(self, title: str, subtitle: str) -> None:
            for child in self._list_box.get_children():
                self._list_box.remove(child)
            self._rows = []
            self._active_row_index = -1

            row = Gtk.ListBoxRow()
            row.set_activatable(False)
            row.set_selectable(False)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.set_margin_top(48)
            box.set_margin_bottom(48)
            box.set_margin_start(20)
            box.set_margin_end(20)

            lbl = Gtk.Label(label=title)
            lbl.set_justify(Gtk.Justification.CENTER)
            lbl.get_style_context().add_class("lerico-focus-empty")
            sub = Gtk.Label(label=subtitle)
            sub.set_justify(Gtk.Justification.CENTER)
            sub.set_line_wrap(True)
            sub.get_style_context().add_class("lerico-focus-empty-sub")

            box.pack_start(lbl, False, False, 0)
            box.pack_start(sub, False, False, 0)
            row.add(box)
            self._list_box.add(row)
            self._list_box.show_all()

        def _rebuild_lyrics_list(self, lines: List[Dict[str, Any]]) -> None:
            for child in self._list_box.get_children():
                self._list_box.remove(child)
            self._rows = []
            self._active_row_index = -1

            for ln in lines:
                if not isinstance(ln, dict):
                    continue
                raw_text = str(ln.get("text") or "")
                start_s = float(ln.get("start") or 0.0)

                row = Gtk.ListBoxRow()
                row.get_style_context().add_class("lerico-focus-row")
                row.set_activatable(True)

                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                lbl = Gtk.Label(label=raw_text)
                lbl.set_xalign(0.0)
                lbl.set_line_wrap(True)
                lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                lbl.get_style_context().add_class("lerico-focus-row-upcoming")

                ts_lbl = Gtk.Label(label=format_time(start_s))
                ts_lbl.set_valign(Gtk.Align.CENTER)
                ts_lbl.get_style_context().add_class("lerico-focus-timecode")

                hbox.pack_start(lbl, True, True, 0)
                hbox.pack_end(ts_lbl, False, False, 0)
                row.add(hbox)
                self._list_box.add(row)
                self._rows.append((row, lbl, ts_lbl, start_s, raw_text))

            self._list_box.show_all()

        def _schedule_scroll_to_active(self) -> None:
            if self._destroyed or self._manual_scroll_paused:
                return
            self._clear_scroll_idle()
            self._scroll_idle_id = GLib.idle_add(self._scroll_to_active_idle)

        def _scroll_to_active_idle(self) -> bool:
            self._scroll_idle_id = 0
            if self._destroyed or self._manual_scroll_paused:
                return False
            idx = self._active_row_index
            if not (0 <= idx < len(self._rows)):
                return False
            row = self._rows[idx][0]
            alloc = row.get_allocation()
            vadj = self._scrolled.get_vadjustment()
            if vadj is None:
                return False
            page_size = vadj.get_page_size()
            target = alloc.y + alloc.height * 0.5 - page_size * 0.435
            max_val = max(0.0, vadj.get_upper() - page_size)
            vadj.set_value(clamp(target, 0.0, max_val))
            return False

        def apply_state(self, state: Optional[Dict[str, Any]]) -> None:
            self._state = state
            new_track_key = build_track_key(state)
            raw_track = state.get("track") if isinstance(state, dict) and isinstance(state.get("track"), dict) else {}
            try:
                new_length_s = max(0.0, float(raw_track.get("length") or 0.0))
            except (TypeError, ValueError):
                new_length_s = 0.0
            if self._dragging and not should_accept_drag_seek(
                self._drag_track_key, new_track_key, new_length_s
            ):
                self._dragging = False
                self._drag_track_key = None
            self._current_track_key = new_track_key

            if not self._daemon_available or not isinstance(state, dict):
                self._length_s = 0.0
                self._offset_s = 0.0
                self._apply_theme("")
                self._load_art("")
                self._title_label.set_text("Lerico")
                self._artist_label.set_text("Daemon not running")
                self._elapsed_label.set_text("0:00")
                self._duration_label.set_text("0:00")
                self._scale.set_sensitive(False)
                self._refetch_btn.set_sensitive(False)
                struct_key: Tuple[Any, ...] = ("disconnected",)
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    self._rebuild_empty_state(
                        "Daemon not running",
                        "Start taskbar-lyrics.service to view synced lyrics.",
                    )
                self._sync_tick_timer()
                return

            track = state.get("track") if isinstance(state.get("track"), dict) else {}
            status = str(state.get("status") or "NoPlayer")
            lyrics_status = str(state.get("lyrics_status") or "none")
            title = str(track.get("title") or "").strip()
            artist = str(track.get("artist") or "").strip()
            art_path = str(state.get("art_path") or track.get("art_path") or "")
            accent_color = str(state.get("accent_color") or track.get("accent_color") or "")

            try:
                self._length_s = max(0.0, float(track.get("length") or 0.0))
            except (TypeError, ValueError):
                self._length_s = 0.0
            try:
                self._offset_s = float(state.get("offset") or 0.0)
            except (TypeError, ValueError):
                self._offset_s = 0.0

            self._apply_theme(accent_color)
            self._load_art(art_path)
            self._title_label.set_text(title or "Lerico")
            self._artist_label.set_text(artist or ("Waiting for player" if status == "NoPlayer" else ""))
            self._duration_label.set_text(format_time(self._length_s))
            self._scale.set_sensitive(self._length_s > 0.0)
            self._refetch_btn.set_sensitive(bool(title or artist))

            lines = state.get("lines") if isinstance(state.get("lines"), list) else []
            if status in ("NoPlayer", "Stopped"):
                struct_key = ("status", status)
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    msg = "Waiting for player" if status == "NoPlayer" else "Playback stopped"
                    self._rebuild_empty_state(msg, "Play a track in any MPRIS media player.")
            elif lyrics_status == "loading":
                struct_key = ("loading", new_track_key)
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    self._rebuild_empty_state("Loading lyrics…", title or "")
            elif lyrics_status == "instrumental":
                struct_key = ("instrumental", new_track_key)
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    self._rebuild_empty_state("Instrumental", "No vocals detected for this track.")
            elif lyrics_status != "found" or not lines:
                struct_key = ("empty", lyrics_status, new_track_key)
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    self._rebuild_empty_state(
                        "No synced lyrics",
                        "Click refresh to retry fetching lyrics.",
                    )
            else:
                struct_key = ("found", new_track_key, len(lines), str(state.get("provider") or ""))
                if struct_key != self._structure_key:
                    self._structure_key = struct_key
                    self._last_quant = None
                    self._rebuild_lyrics_list(lines)

            self._update_progress(time.monotonic())
            self._sync_tick_timer()

        def _update_progress(self, now_mono: float) -> None:
            if not isinstance(self._state, dict):
                return
            pos = effective_position(self._state, now_mono)
            display_pos = max(0.0, pos - self._offset_s)
            if not self._dragging:
                self._elapsed_label.set_text(format_time(display_pos))
                if self._length_s > 0.0:
                    self._updating_scale = True
                    self._scale.set_value(clamp(display_pos / self._length_s, 0.0, 1.0))
                    self._updating_scale = False

            if self._state.get("lyrics_status") != "found" or not self._rows:
                return
            lines = self._state.get("lines") if isinstance(self._state.get("lines"), list) else []
            raw_idx = self._state.get("line_index", -1)
            active_idx = int(raw_idx) if isinstance(raw_idx, (int, float)) else -1

            if active_idx != self._active_row_index:
                self._active_row_index = active_idx
                self._last_quant = None
                for idx, (_row, lbl, _ts, _start, raw_text) in enumerate(self._rows):
                    ctx = lbl.get_style_context()
                    ctx.remove_class("lerico-focus-row-past")
                    ctx.remove_class("lerico-focus-row-upcoming")
                    ctx.remove_class("lerico-focus-row-active")
                    if idx == active_idx:
                        ctx.add_class("lerico-focus-row-active")
                    elif idx < active_idx:
                        ctx.add_class("lerico-focus-row-past")
                        lbl.set_text(raw_text)
                    else:
                        ctx.add_class("lerico-focus-row-upcoming")
                        lbl.set_text(raw_text)
                self._schedule_scroll_to_active()

            if 0 <= active_idx < len(self._rows) and active_idx < len(lines):
                ln = lines[active_idx]
                next_start = None
                if active_idx + 1 < len(lines) and isinstance(lines[active_idx + 1], dict):
                    val = lines[active_idx + 1].get("start")
                    if isinstance(val, (int, float)) and math.isfinite(val):
                        next_start = float(val)
                from .highlight import sung_chars_dict

                sung = sung_chars_dict(ln, pos, next_start)
                quant = int(round(sung * 4.0))
                if quant != self._last_quant:
                    self._last_quant = quant
                    raw_text = self._rows[active_idx][4]
                    markup = build_pango_markup(raw_text, sung, self._colors["sung"], self._colors["unsung"])
                    self._rows[active_idx][1].set_markup(markup)

        def show_window(self) -> bool:
            if self._destroyed:
                return False
            self._window.show_all()
            if not self._manual_scroll_paused:
                self._follow_btn.hide()
            self._window.present()
            self._refresh_from_daemon()
            self._sync_tick_timer()
            return True

        def hide_window(self) -> bool:
            if self._destroyed:
                return False
            self._window.hide()
            self._clear_tick_timer()
            return True

        def toggle_window(self) -> bool:
            if self._destroyed:
                return False
            if self._window.get_visible():
                self.hide_window()
                return False
            return self.show_window()

        def close_window(self) -> bool:
            if self._destroyed:
                return True
            self._window.destroy()
            return True

        def _on_key_press(self, _widget: Any, event: Any) -> bool:
            if event.keyval == Gdk.KEY_Escape:
                self.close_window()
                return True
            return False

        def _on_delete_event(self, _widget: Any, _event: Any) -> bool:
            self.close_window()
            return True

        def _on_destroy(self, _widget: Any) -> None:
            if self._destroyed:
                return
            self._destroyed = True
            self._clear_tick_timer()
            self._clear_manual_scroll_timer()
            self._clear_scroll_idle()
            for match in self._signal_matches:
                try:
                    match.remove()
                except Exception:
                    pass
            self._signal_matches.clear()
            Gtk.main_quit()

    app = FocusWindowApp()
    _service = FocusDbusService(bus_name_obj, app)

    def handle_unix_signal(*_args: Any) -> bool:
        app.close_window()
        return False

    try:
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, handle_unix_signal)
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, handle_unix_signal)
    except (AttributeError, TypeError):
        signal.signal(signal.SIGINT, lambda _s, _f: GLib.idle_add(handle_unix_signal))
        signal.signal(signal.SIGTERM, lambda _s, _f: GLib.idle_add(handle_unix_signal))

    app.show_window()
    Gtk.main()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    if args.show:
        action = "show"
    elif args.hide:
        action = "hide"
    elif args.close:
        action = "close"
    else:
        action = "toggle"
    return _run_focus_app(args, action)


if __name__ == "__main__":
    raise SystemExit(main())
