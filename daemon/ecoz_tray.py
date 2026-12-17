"""ecoz's tray icon (StatusNotifierItem): the phone's status and quick actions, one click away.

Works on KDE Plasma natively and on GNOME with the AppIndicator extension. Shown with
`ecoz tray`, or at every login when "Show tray icon" is on in the app's Settings.

The menu shows whether the phone is connected, sends or fetches the clipboard, rings the phone,
opens any page of the app, and switches the settings you change most. The switches are the same
flag files the service and the app use, so all three always agree.
"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ecoz"
REPO = Path(__file__).resolve().parent.parent
# ecoz the cat, installed by install.sh into the user's icon theme; IconThemePath helps hosts that
# don't look there, and IconPixmap is the last resort for hosts that can't find the name at all.
ICON_NAME = "ecoz-symbolic"
ICON_THEME_PATH = str(Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "icons")
BUS_NAME = "app.ecoz.Tray"  # owning it keeps a second tray icon from appearing
QUIT_ID = 12                  # the app's Settings hides the tray by "clicking" this item
POLL_SECONDS = 5             # only while the service is down: try its change feed again
RING_SECONDS = 60             # the phone stops by itself after a minute

# id, label, flag file, whether the file's presence means ON
TOGGLES = [
    (15, "Share What I Copy", "clipboard-sync-off", False),
    (16, "Lock When Phone Walks Away", "autolock-on", True),
    (17, "Ask Before Accepting Files", "confirm-incoming-off", False),
]
PAGES = [(8, "Texts", "texts"), (9, "Notifications", "notifications"), (10, "Notes", "notes"),
         (11, "Files", "files"), (13, "Calls", "calls")]

SNI_XML = """<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s" name="status"/></signal>
  </interface>
</node>"""

DBUSMENU_XML = """<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="a(ia{sv})" name="properties" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="name" direction="in"/>
      <arg type="v" name="value" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" name="events" direction="in"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="ai" name="updatesNeeded" direction="out"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg type="u" name="revision"/>
      <arg type="i" name="parent"/>
    </signal>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})" name="updatedProps"/>
      <arg type="a(ias)" name="removedProps"/>
    </signal>
  </interface>
</node>"""



# ecoz the cat, as a still picture for the tooltip: a few ellipses and triangles in 100 x 124 units,
# rasterised once in plain Python (no Cairo, so the tray stays small) and kept.
_SLATE, _CREAM, _CORAL, _PINK = (0x2B, 0x34, 0x40), (0xF6, 0xEB, 0xD9), (0xFF, 0x8A, 0x65), (0xFF, 0xB4, 0xAB)
# ("e", colour, cx, cy, rx, ry) is an ellipse; ("t", colour, (x, y) * 3) a triangle. Later shapes are on top.
_SHAPES = [("e", _SLATE, 50, 88, 28, 26), ("e", _CREAM, 50, 92, 15, 18),
           ("e", _CREAM, 41, 110, 6.5, 5), ("e", _CREAM, 59, 110, 6.5, 5),
           ("t", _SLATE, (28, 42), (31, 14), (46, 32)), ("t", _SLATE, (72, 42), (69, 14), (54, 32)),
           ("t", _PINK, (33, 36), (33, 22), (42, 32)), ("t", _PINK, (67, 36), (67, 22), (58, 32)),
           ("e", _SLATE, 50, 52, 30, 25),
           ("e", _CREAM, 39, 48, 5.6, 6), ("e", _CREAM, 61, 48, 5.6, 6),
           ("e", _SLATE, 39, 48.5, 2.2, 4.4), ("e", _SLATE, 61, 48.5, 2.2, 4.4),
           ("e", _CREAM, 50, 60, 12, 8.5), ("t", _CORAL, (46.5, 55.5), (53.5, 55.5), (50, 59.5))]
_PIXMAP = []


_MIDDLE_Y = (14 + 115) / 2  # the cat in its 100 x 124 frame runs from the ear tips (14) to the paws (115)


def _inside(shape, x, y):
    if shape[0] == "e":
        _, _, cx, cy, rx, ry = shape
        return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1
    (ax, ay), (bx, by), (cx, cy) = shape[2:]
    d1 = (x - bx) * (ay - by) - (ax - bx) * (y - by)
    d2 = (x - cx) * (by - cy) - (bx - cx) * (y - cy)
    d3 = (x - ax) * (cy - ay) - (cx - ax) * (y - ay)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def ecoz_pixmap(size=32):
    """(width, height, ARGB32 bytes) for the StatusNotifierItem tooltip."""
    if _PIXMAP:
        return _PIXMAP[0]
    scale, data = 124.0 / size, bytearray()
    offset = (size * scale - 100) / 2
    rise = _MIDDLE_Y - 62  # the drawing's middle onto the square's middle
    for py in range(size):
        for px in range(size):
            hits = {}
            for sy in (0.25, 0.75):
                for sx in (0.25, 0.75):
                    x, y = (px + sx) * scale - offset, (py + sy) * scale + rise
                    top = None
                    for shape in _SHAPES:
                        if _inside(shape, x, y):
                            top = shape[1]
                    hits[top] = hits.get(top, 0) + 1
            covered = 4 - hits.get(None, 0)
            r = g = b = 0
            for colour, n in hits.items():
                if colour:
                    r, g, b = r + colour[0] * n, g + colour[1] * n, b + colour[2] * n
            data += bytes((covered * 255 // 4,) + ((r // covered, g // covered, b // covered) if covered else (0, 0, 0)))
    _PIXMAP.append((size, size, bytes(data)))
    return _PIXMAP[0]


class EcozTray:
    def __init__(self, bus="session"):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION) if bus == "session" else bus
        self.status = None            # the service's /v1/status, or None while it isn't running
        self._ringing_until = 0.0
        self.revision = 1
        self._signature = self._layout_signature()
        self.loop = None

    # ---- the menu as data ---------------------------------------------------------------
    def status_text(self):
        s = self.status
        if s is None:
            return "ecoz service isn't running"
        if s.get("phone_connected"):
            return f"Phone connected ({s.get('phone_address')})" if s.get("phone_address") else "Phone connected"
        return "Phone not connected" if s.get("paired") else "No phone paired"

    def battery_text(self):
        """'Phone 54%, charging · Laptop 80%', or None when no level is known."""
        if self.status is None:
            return None
        if str(REPO / "daemon") not in sys.path:
            sys.path.insert(0, str(REPO / "daemon"))
        from ecoz_battery import battery_line
        return battery_line(self.status.get("battery"))

    def network_text(self):
        """A line about the phone's hotspot (and data used on it), or None when it doesn't apply."""
        net = (self.status or {}).get("network") or {}
        if net.get("tethered"):
            used = net.get("data_used")
            if used is None:
                return "On the phone's hotspot"
            size = f"{used / 1e9:.2f} GB" if used >= 1e9 else f"{used / 1e6:.1f} MB"
            return f"On the phone's hotspot: {size} used"
        return None

    def live_lines(self):
        """The phone's live activities (a delivery, a ride, a timer), one line each."""
        if str(REPO / "daemon") not in sys.path:
            sys.path.insert(0, str(REPO / "daemon"))
        from ecoz_live import lines
        return lines(self.status)

    def ringing(self):
        return time.monotonic() < self._ringing_until

    def items(self):
        """The menu, top to bottom: {"id", "label", "kind", "enabled", "checked"}."""
        running = self.status is not None
        connected = bool(running and self.status.get("phone_connected"))

        def item(id_, label, kind="action", enabled=True, checked=None):
            return {"id": id_, "label": label, "kind": kind, "enabled": enabled, "checked": checked}

        sep = iter(range(100, 200))
        menu = [
            item(1, self.status_text(), kind="label", enabled=False),
            *([item(7, battery, kind="label", enabled=False)] if (battery := self.battery_text()) else []),
            *([item(3, self.network_text(), kind="label", enabled=False)] if self.network_text() else []),
            *[item(30 + n, line, kind="label", enabled=False) for n, line in enumerate(self.live_lines())],
            item(2, "Open ecoz"),
            item(next(sep), "", kind="separator"),
            item(4, "Send Clipboard to Phone", enabled=running),
            item(5, "Get Phone's Clipboard", enabled=running),
            item(6, "Stop Ringing" if self.ringing() else "Ring My Phone", enabled=connected),
            item(next(sep), "", kind="separator"),
            *[item(id_, label) for id_, label, _page in PAGES],
            item(next(sep), "", kind="separator"),
            *[item(id_, label, kind="toggle", checked=(CONF / flag).exists() == on_when_present)
              for id_, label, flag, on_when_present in TOGGLES],
            item(next(sep), "", kind="separator"),
            item(19, "Pair a Phone…"),
            item(20, "Settings…"),
            item(next(sep), "", kind="separator"),
            item(QUIT_ID, "Hide Tray Icon"),
        ]
        return menu

    def _layout_signature(self):
        return tuple((i["id"], i["label"], i["enabled"], i["checked"]) for i in self.items())

    def _changed(self):
        """Tell the panel to re-read the menu, if anything in it differs."""
        signature = self._layout_signature()
        if signature == self._signature:
            return
        self._signature = signature
        self.revision += 1
        if self.bus is not None and self.loop is not None:
            self.bus.emit_signal(None, "/MenuBar", "com.canonical.dbusmenu", "LayoutUpdated",
                                 GLib.Variant("(ui)", (self.revision, 0)))
            self.bus.emit_signal(None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewToolTip", None)

    def set_status(self, status):
        self.status = status
        self._changed()

    # ---- what the items do ------------------------------------------------------------
    def activate(self, item_id):
        if item_id == 2:
            self._app()
        elif item_id == 4:
            self._cli("send")
        elif item_id == 5:
            self._cli("pull")
        elif item_id == 6:
            if self.ringing():
                self._ringing_until = 0.0
                self._cli("ring", "stop")
            else:
                self._ringing_until = time.monotonic() + RING_SECONDS
                self._cli("ring")
                if self.loop is not None:
                    GLib.timeout_add_seconds(RING_SECONDS + 1, lambda: self._changed() or False)
        elif item_id == 19:
            self._app("pair")
        elif item_id == 20:
            self._app("settings")
        elif item_id == QUIT_ID:
            self._quit()
        else:
            page = next((p for i, _l, p in PAGES if i == item_id), None)
            toggle = next((t for t in TOGGLES if t[0] == item_id), None)
            if page:
                self._app(page)
            elif toggle:
                _id, _label, flag, on_when_present = toggle
                currently_on = (CONF / flag).exists() == on_when_present
                CONF.mkdir(parents=True, exist_ok=True)
                if (not currently_on) == on_when_present:
                    (CONF / flag).touch()
                else:
                    (CONF / flag).unlink(missing_ok=True)
        self._changed()

    def _app(self, page=None):
        subprocess.Popen([sys.executable, "-I", str(REPO / "daemon" / "ecoz_app.py"), *([page] if page else [])],
                         stdin=subprocess.DEVNULL, start_new_session=True)

    def _cli(self, *args):
        # not from a terminal, so the command reports through a desktop notification
        subprocess.Popen([str(REPO / "bin" / "ecoz"), *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, start_new_session=True)

    def _quit(self):
        if self.loop is not None:
            self.loop.quit()

    # ---- live status ------------------------------------------------------------------
    def refresh(self):
        """Fetch the service's status on a short-lived thread and show it (the menu is about to open)."""
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        try:
            sys.path.insert(0, str(REPO / "daemon"))
            from ecoz_ui import client
            status = client.status()
        except Exception:  # the service isn't running (or not yet)
            status = None
        GLib.idle_add(lambda: self.set_status(status) or False)

    def _follow(self):
        """Hold the service's change feed open (/v1/status/follow) and fetch the status only when it moves.

        The service writes a line when the connection, a call, the battery or the phone's distance
        changes, and a blank one a minute otherwise, so the tray sleeps in between instead of asking
        every few seconds. Menu-only lines (data used, live activities) are refreshed when the menu opens.
        Only while the service is down does it try again every POLL_SECONDS.
        """
        import http.client
        sys.path.insert(0, str(REPO / "daemon"))
        import ecoz_statusbar
        while True:
            try:
                conn, headers = ecoz_statusbar._connect(CONF, ecoz_statusbar.KEEPALIVE_SECONDS * 2)
                conn.request("GET", "/v1/status/follow", headers=headers)
                resp = conn.getresponse()
                if resp.status != 200:
                    raise OSError(f"status {resp.status}")
                for raw in resp:
                    if raw.strip():
                        self._fetch()
                raise OSError("closed")
            except (OSError, ValueError, http.client.HTTPException):
                GLib.idle_add(lambda: self.set_status(None) or False)
                time.sleep(POLL_SECONDS)

    # ---- D-Bus: StatusNotifierItem ----------------------------------------------------
    def _sni_method_call(self, _conn, _sender, _path, _iface, method, _params, invocation):
        if method == "Activate":
            self._app()
        invocation.return_value(None)

    def _sni_get_property(self, _conn, _sender, _path, _iface, prop):
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "ecoz"),
            "Title": GLib.Variant("s", "ecoz"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", ICON_NAME),
            "IconThemePath": GLib.Variant("s", ICON_THEME_PATH),
            "IconPixmap": GLib.Variant("a(iiay)", [ecoz_pixmap()]),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "AttentionMovieName": GLib.Variant("s", ""),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [ecoz_pixmap()], "ecoz", self.status_text())),
            "ItemIsMenu": GLib.Variant("b", True),
            "Menu": GLib.Variant("o", "/MenuBar"),
        }.get(prop)

    # ---- D-Bus: com.canonical.dbusmenu ------------------------------------------------
    @staticmethod
    def _props(item):
        if item["kind"] == "separator":
            return {"type": GLib.Variant("s", "separator"), "visible": GLib.Variant("b", True)}
        props = {"label": GLib.Variant("s", item["label"].replace("_", "__")),  # "_" marks a mnemonic
                 "enabled": GLib.Variant("b", item["enabled"]), "visible": GLib.Variant("b", True)}
        if item["kind"] == "toggle":
            props["toggle-type"] = GLib.Variant("s", "checkmark")
            props["toggle-state"] = GLib.Variant("i", 1 if item["checked"] else 0)
        return props

    def _menu_method_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        items = self.items()
        if method == "GetLayout":
            children = [GLib.Variant("(ia{sv}av)", (i["id"], self._props(i), [])) for i in items]
            root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, root)))
        elif method == "GetGroupProperties":
            ids = set(params.unpack()[0])
            found = [(i["id"], self._props(i)) for i in items if not ids or i["id"] in ids]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (found,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            item = next((i for i in items if i["id"] == item_id), None)
            value = self._props(item).get(name) if item else None
            invocation.return_value(GLib.Variant("(v)", (value or GLib.Variant("s", ""),)))
        elif method == "Event":
            item_id, event, _data, _time = params.unpack()
            if event == "clicked":
                GLib.idle_add(lambda: self.activate(item_id) or False)
            invocation.return_value(None)
        elif method == "EventGroup":
            for item_id, event, _data, _time in params.unpack()[0]:
                if event == "clicked":
                    GLib.idle_add(lambda i=item_id: self.activate(i) or False)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            before = self.revision
            self._changed()  # the switches may have been changed in the app or with the CLI
            self.refresh()  # data used and live activities aren't on the change feed
            invocation.return_value(GLib.Variant("(b)", (self.revision != before,)))
        elif method == "AboutToShowGroup":
            self._changed()
            self.refresh()
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))

    def _menu_get_property(self, _conn, _sender, _path, _iface, prop):
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(prop)

    def run(self):
        owned = self.bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
            GLib.Variant("(su)", (BUS_NAME, 4)), GLib.VariantType("(u)"),  # 4 = DO_NOT_QUEUE
            Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        if owned != 1:  # 1 = PRIMARY_OWNER: another tray icon is already showing
            return
        self.bus.register_object("/StatusNotifierItem", Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0],
                                 self._sni_method_call, self._sni_get_property, None)
        self.bus.register_object("/MenuBar", Gio.DBusNodeInfo.new_for_xml(DBUSMENU_XML).interfaces[0],
                                 self._menu_method_call, self._menu_get_property, None)
        try:
            self.bus.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
                               "org.kde.StatusNotifierWatcher", "RegisterStatusNotifierItem",
                               GLib.Variant("(s)", (BUS_NAME,)), None, Gio.DBusCallFlags.NONE, 2000, None)
        except GLib.Error as e:
            print(f"ecoz tray: no panel to show the icon in ({e.message})", file=sys.stderr)
        self.loop = GLib.MainLoop()
        threading.Thread(target=self._follow, daemon=True, name="status-follow").start()
        self.loop.run()


def main():
    EcozTray().run()


if __name__ == "__main__":
    main()
