"""Share a Wi-Fi network the laptop knows with the phone.

The laptop lists its saved Wi-Fi networks from NetworkManager and, for the one you pick, asks
NetworkManager for its password (GetSecrets). NetworkManager checks with polkit first, so you may be
asked for your password. The network goes to the phone over the paired connection, where Android
asks before saving it. The password is never logged or written anywhere by Penger.

Only personal networks travel: open, WPA/WPA2 (PSK) and WPA3 (SAE). Enterprise networks need
certificates and settings Android won't take from an app, and WEP is gone from Android.

The other way round isn't possible: Android doesn't let apps read the phone's saved Wi-Fi passwords.
"""
import json

NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
SETTINGS_PATH = "/org/freedesktop/NetworkManager/Settings"
SETTINGS_IFACE = "org.freedesktop.NetworkManager.Settings"
CONNECTION_IFACE = "org.freedesktop.NetworkManager.Settings.Connection"
PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"
WIRELESS, SECURITY = "802-11-wireless", "802-11-wireless-security"
KEY_MGMT = {"wpa-psk": "wpa", "sae": "sae"}


def _call(path, iface, method, args=None, reply=None, timeout=5000, interactive=False):
    """One call to NetworkManager on the system bus; returns the unpacked reply tuple."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
    flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
    result = bus.call_sync(NM, path, iface, method, GLib.Variant(*args) if args else None,
                           GLib.VariantType(reply) if reply else None, flags, timeout, None)
    return result.unpack()


def _ssid(raw):
    data = bytes(raw or b"")
    try:
        return data.decode()
    except UnicodeDecodeError:
        return None  # Android takes the SSID as text, so a non-UTF-8 name can't be shared


def _security(settings):
    """("open" | "wpa" | "sae", None) or (None, reason it can't be shared)."""
    security = settings.get(SECURITY)
    if not security:
        return "open", None
    key_mgmt = security.get("key-mgmt", "")
    if key_mgmt in KEY_MGMT:
        return KEY_MGMT[key_mgmt], None
    if key_mgmt == "owe":
        return None, "Enhanced Open networks can't be shared yet"
    if key_mgmt.startswith("wpa-eap"):
        return None, "enterprise (802.1X) networks need certificates the phone must set up itself"
    return None, "WEP networks aren't supported by Android"


def _active_paths(call):
    try:
        active = call(NM_PATH, PROPERTIES_IFACE, "Get", ("(ss)", (NM, "ActiveConnections")), "(v)")[0]
        return {call(path, PROPERTIES_IFACE, "Get", ("(ss)", ("org.freedesktop.NetworkManager.Connection.Active",
                                                                 "Connection")), "(v)")[0] for path in active}
    except Exception:
        return set()


def saved_networks(call=_call):
    """The laptop's saved Wi-Fi networks, the one in use first, then the most recently used."""
    active = _active_paths(call)
    networks = []
    for path in call(SETTINGS_PATH, SETTINGS_IFACE, "ListConnections", None, "(ao)")[0]:
        try:
            settings = call(path, CONNECTION_IFACE, "GetSettings", None, "(a{sa{sv}})")[0]
        except Exception:
            continue
        connection, wireless = settings.get("connection", {}), settings.get(WIRELESS)
        if connection.get("type") != WIRELESS or not wireless or wireless.get("mode", "infrastructure") != "infrastructure":
            continue
        ssid = _ssid(wireless.get("ssid"))
        if not ssid:
            continue
        security, problem = _security(settings)
        networks.append({"ssid": ssid, "path": path, "security": security, "problem": problem,
                         "hidden": bool(wireless.get("hidden", False)), "active": path in active,
                         "timestamp": int(connection.get("timestamp", 0))})
    networks.sort(key=lambda n: (not n["active"], -n["timestamp"], n["ssid"].lower()))
    seen, unique = set(), []
    for n in networks:  # the same network saved twice: keep the newest
        if n["ssid"] not in seen:
            seen.add(n["ssid"])
            unique.append(n)
    return unique


def find(networks, ssid=None):
    """The network named ssid, or with none given, the one the laptop is on now."""
    for n in networks:
        if (ssid is None and n["active"]) or (ssid is not None and n["ssid"] == ssid):
            return n
    return None


def password(network, call=_call):
    """The network's password from NetworkManager (polkit may ask you first). None for open networks.

    Raises PermissionError when NetworkManager refuses or has no password stored for it.
    """
    if network["security"] == "open":
        return None
    try:
        secrets = call(network["path"], CONNECTION_IFACE, "GetSecrets", ("(s)", (SECURITY,)), "(a{sa{sv}})",
                       timeout=120_000, interactive=True)[0]
    except Exception as e:  # not authorized, or the secret agent (the wallet) is locked or absent
        raise PermissionError(str(e).split(":")[-1].strip() or "NetworkManager refused") from None
    psk = secrets.get(SECURITY, {}).get("psk")
    if not psk:
        raise PermissionError("NetworkManager has no password stored for this network")
    return psk


def payload(network, psk):
    """What goes to the phone."""
    return json.dumps({"ssid": network["ssid"], "security": network["security"], "hidden": network["hidden"],
                       **({"password": psk} if psk is not None else {})})


def check(value):
    """None if value is a network the phone can be sent, else why not. Runs in the service on every push."""
    try:
        msg = json.loads(value)
        ssid, security = msg["ssid"], msg["security"]
        psk = msg.get("password")
    except (ValueError, KeyError, TypeError):
        return "bad network"
    if not isinstance(ssid, str) or not 0 < len(ssid.encode()) <= 32:
        return "bad network name"
    if security == "open":
        return None if psk is None else "an open network has no password"
    if security not in ("wpa", "sae") or not isinstance(psk, str):
        return "unsupported security"
    if not (8 <= len(psk) <= 63 or (len(psk) == 64 and all(c in "0123456789abcdefABCDEF" for c in psk))):
        return "bad password length"
    return None


def result_message(value):
    """(summary, body) for the phone's answer {"ssid", "saved"}, or None if malformed."""
    try:
        msg = json.loads(value)
        ssid, saved = str(msg["ssid"])[:64], bool(msg["saved"])
    except (ValueError, KeyError, TypeError):
        return None
    return ("Phone saved Wi-Fi" if saved else "Phone didn't save Wi-Fi", ssid)
