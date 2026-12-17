"""The few NetworkManager D-Bus calls Penger needs, in one place.

Penger talks to NetworkManager over D-Bus rather than through `nmcli` wherever it can: a call costs no
process, and NetworkManager's own signals tell us when something changed, so nothing has to poll.
Every method is synchronous with a short timeout; callers run them on the network thread.
"""
NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
SETTINGS_PATH = "/org/freedesktop/NetworkManager/Settings"
PROPS = "org.freedesktop.DBus.Properties"
ACTIVE = "org.freedesktop.NetworkManager.Connection.Active"
DEVICE = "org.freedesktop.NetworkManager.Device"
WIRELESS = "org.freedesktop.NetworkManager.Device.Wireless"
SETTINGS = "org.freedesktop.NetworkManager.Settings"
CONNECTION = "org.freedesktop.NetworkManager.Settings.Connection"

DEVICE_TYPE_WIFI = 2
WIFI_CAP_AP = 0x40        # NM_WIFI_DEVICE_CAP_AP: the card can be an access point

# NMState and NMConnectivityState
STATE_ASLEEP, STATE_DISCONNECTED, STATE_CONNECTED_LOCAL = 10, 20, 50
CONNECTIVITY_NONE, CONNECTIVITY_LIMITED, CONNECTIVITY_FULL = 1, 3, 4


def offline(state, connectivity):
    """No internet: the link is down or local-only, or NetworkManager's own internet check failed."""
    if state in (STATE_ASLEEP, STATE_DISCONNECTED, STATE_CONNECTED_LOCAL):
        return True
    return connectivity in (CONNECTIVITY_NONE, CONNECTIVITY_LIMITED)


def ssid_text(raw):
    return bytes(raw).decode("utf-8", "replace")


class NetworkManager:
    """Thin wrapper over the system bus connection. [bus] is a Gio.DBusConnection."""

    def __init__(self, bus):
        self.bus = bus

    # ---- plumbing --------------------------------------------------------------------
    def call(self, path, iface, method, params=None, reply=None, timeout=5000):
        from gi.repository import Gio, GLib
        result = self.bus.call_sync(NM, path, iface, method, params, GLib.VariantType(reply) if reply else None,
                                    Gio.DBusCallFlags.NONE, timeout, None)
        return result.unpack() if result is not None else None

    def get(self, path, iface, prop):
        from gi.repository import GLib
        return self.call(path, PROPS, "Get", GLib.Variant("(ss)", (iface, prop)), "(v)")[0]

    # ---- the overall state -------------------------------------------------------------
    def state(self):
        return self.get(NM_PATH, NM, "State")

    def connectivity(self):
        return self.get(NM_PATH, NM, "Connectivity")

    def primary(self):
        """The connection that carries the default route: {"path", "uuid", "id", "type", "devices", "gateway"}, or None."""
        path = self.get(NM_PATH, NM, "PrimaryConnection")
        if not path or path == "/":
            return None
        return self.active(path)

    def active(self, path):
        try:
            ip4 = self.get(path, ACTIVE, "Ip4Config")
            gateway = self.get(ip4, "org.freedesktop.NetworkManager.IP4Config", "Gateway") if ip4 not in ("", "/") else ""
            return {"path": path, "uuid": self.get(path, ACTIVE, "Uuid"), "id": self.get(path, ACTIVE, "Id"),
                    "type": self.get(path, ACTIVE, "Type"), "devices": list(self.get(path, ACTIVE, "Devices")),
                    "gateway": gateway}
        except Exception:  # it went away while we were asking
            return None

    def wifi_devices(self):
        """[{"path", "iface", "ap_capable", "active"}] for every Wi-Fi card."""
        found = []
        for path in self.call(NM_PATH, NM, "GetDevices", None, "(ao)")[0]:
            if self.get(path, DEVICE, "DeviceType") != DEVICE_TYPE_WIFI:
                continue
            found.append({"path": path, "iface": self.get(path, DEVICE, "Interface"),
                          "ap_capable": bool(self.get(path, WIRELESS, "WirelessCapabilities") & WIFI_CAP_AP),
                          "active": self.get(path, DEVICE, "ActiveConnection")})
        return found

    def iface_of(self, device_path):
        return self.get(device_path, DEVICE, "Interface")

    # ---- Wi-Fi scanning ----------------------------------------------------------------
    def request_scan(self, device_path):
        """Ask the card to scan now. NetworkManager refuses if it scanned moments ago; that's fine."""
        from gi.repository import GLib
        try:
            self.call(device_path, WIRELESS, "RequestScan", GLib.Variant("(a{sv})", ({},)))
        except Exception:
            pass

    def access_point_ssid(self, ap_path):
        try:
            return ssid_text(self.get(ap_path, "org.freedesktop.NetworkManager.AccessPoint", "Ssid"))
        except Exception:
            return None

    def visible_ssids(self, device_path):
        aps = self.call(device_path, WIRELESS, "GetAllAccessPoints", None, "(ao)")[0]
        return {self.access_point_ssid(ap) for ap in aps} - {None}

    # ---- saved connections -------------------------------------------------------------
    def connection_path(self, uuid):
        from gi.repository import GLib
        try:
            return self.call(SETTINGS_PATH, SETTINGS, "GetConnectionByUuid", GLib.Variant("(s)", (uuid,)), "(o)")[0]
        except Exception:
            return None

    def connection_settings(self, path):
        return self.call(path, CONNECTION, "GetSettings", None, "(a{sa{sv}})")[0]

    def saved_wifi(self):
        """[(uuid, name, ssid)] for every saved Wi-Fi client connection (not access points), by name."""
        found = []
        for path in self.call(SETTINGS_PATH, SETTINGS, "ListConnections", None, "(ao)")[0]:
            try:
                s = self.connection_settings(path)
            except Exception:
                continue
            wifi = s.get("802-11-wireless", {})
            if s.get("connection", {}).get("type") != "802-11-wireless" or wifi.get("mode", "infrastructure") != "infrastructure":
                continue
            found.append((s["connection"]["uuid"], s["connection"].get("id", ""), ssid_text(wifi.get("ssid", b""))))
        return sorted(found, key=lambda c: c[1].lower())

    def ssid_of(self, uuid):
        path = self.connection_path(uuid)
        if not path:
            return None
        try:
            raw = self.connection_settings(path).get("802-11-wireless", {}).get("ssid")
        except Exception:
            return None
        return ssid_text(raw) if raw else None

    # ---- activating ----------------------------------------------------------------------
    def activate(self, uuid, device_path):
        """Bring up a saved connection on a device now. Returns the active connection's path."""
        from gi.repository import GLib
        conn = self.connection_path(uuid)
        if not conn:
            raise LookupError(f"no saved connection {uuid}")
        return self.call(NM_PATH, NM, "ActivateConnection", GLib.Variant("(ooo)", (conn, device_path, "/")), "(o)")[0]

    def add_and_activate(self, settings, device_path):
        """Create a connection that NetworkManager forgets once it goes down (never written to disk) and start it."""
        from gi.repository import GLib
        result = self.call(NM_PATH, NM, "AddAndActivateConnection2", GLib.Variant(
            "(a{sa{sv}}ooa{sv})", (settings, device_path, "/", {"persist": GLib.Variant("s", "volatile")})),
            "(ooa{sv})", timeout=20000)
        return result[1]

    def deactivate(self, active_path):
        from gi.repository import GLib
        try:
            self.call(NM_PATH, NM, "DeactivateConnection", GLib.Variant("(o)", (active_path,)))
        except Exception:
            pass

    def is_active(self, active_path):
        try:
            return active_path in self.get(NM_PATH, NM, "ActiveConnections")
        except Exception:
            return False
