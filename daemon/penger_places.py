"""Places: how careful to be depends on which Wi-Fi network the laptop is on.

You mark networks Home, Trusted or Public (in the app's Settings, or `penger place public` while
connected). Unmarked networks, wired networks and no network use the defaults.

  Home     the defaults.
  Trusted  the defaults, but files from the phone are always asked about first.
  Public   lock sooner when the phone walks away, show phone notifications without their content
           (just "New notification" from the app), and always ask before accepting files.

The network's name comes from NetworkManager over D-Bus, and is re-read only when NetworkManager
signals that the primary connection changed. Nothing is polled.
"""
import json

KINDS = ("home", "trusted", "public")
PUBLIC_LOCK_AFTER = 10  # seconds away before locking on a public network (penger_lock.LOCK_AFTER otherwise)
NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
ACTIVE = "org.freedesktop.NetworkManager.Connection.Active"


def _prop(bus, path, iface, name):
    from gi.repository import Gio, GLib
    return bus.call_sync(NM, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, name)),
                         GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]


def current_ssid(bus=None):
    """The Wi-Fi network the laptop is on (the primary one, or any under a VPN), or None."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM)
        primary = _prop(bus, NM_PATH, NM, "PrimaryConnection")
        candidates = [primary] if primary not in ("", "/") else []
        candidates += [c for c in _prop(bus, NM_PATH, NM, "ActiveConnections") if c != primary]
        for path in candidates:
            if _prop(bus, path, ACTIVE, "Type") != "802-11-wireless":
                continue
            ap = _prop(bus, path, ACTIVE, "SpecificObject")
            if ap and ap != "/":
                ssid = bytes(_prop(bus, ap, "org.freedesktop.NetworkManager.AccessPoint", "Ssid"))
                if ssid:
                    return ssid.decode("utf-8", "replace")
            return _prop(bus, path, ACTIVE, "Id") or None  # the saved connection's name
    except Exception:
        pass
    return None


class Places:
    def __init__(self, conf):
        self.file = conf / "places.json"
        self.ssid = None      # the current Wi-Fi network, kept up to date by watch()
        self.marks = self.load()
        self._watch = None
        self.listeners = []   # fn(kind), called when the current place's kind changes (another network, a new mark)

    # ---- the user's marks ---------------------------------------------------------------------
    def load(self):
        try:
            marks = json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}
        return {str(k): v for k, v in marks.items() if v in KINDS} if isinstance(marks, dict) else {}

    def mark(self, ssid, kind):
        """kind is one of KINDS, or None to forget the network."""
        marks = self.load()
        if kind is None:
            marks.pop(ssid, None)
        elif kind in KINDS:
            marks[ssid] = kind
        else:
            raise ValueError(kind)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(marks, indent=1, sort_keys=True))
        tmp.replace(self.file)
        self.marks = marks

    def reload(self):
        before = self.kind()
        self.marks = self.load()
        if self.kind() != before:
            self._tell()

    def _tell(self):
        for fn in list(self.listeners):
            try:
                fn(self.kind())
            except Exception:
                pass  # a listener's hiccup must not stop the network watch

    # ---- what the current place means -----------------------------------------------------------
    def kind(self):
        return self.marks.get(self.ssid) if self.ssid else None

    def lock_after(self, default):
        return PUBLIC_LOCK_AFTER if self.kind() == "public" else default

    def hide_content(self):
        return self.kind() == "public"

    def ask_for_files(self):
        return self.kind() in ("public", "trusted")

    # ---- following NetworkManager ---------------------------------------------------------------
    def watch(self, log=lambda *_: None):
        """Subscribe to NetworkManager's change signal. Call on the thread whose loop delivers it."""
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

        def refresh():
            before, self.ssid = self.ssid, current_ssid(bus)
            if self.ssid != before:
                log(f"network is now {'a ' + self.kind() + ' place' if self.kind() else 'unmarked'}")
                self._tell()

        def changed(_bus, _sender, _path, _iface, _signal, params):
            _name, props, _invalidated = params.unpack()
            if "PrimaryConnection" in props or "ActiveConnections" in props:
                refresh()

        bus.signal_subscribe(NM, "org.freedesktop.DBus.Properties", "PropertiesChanged", NM_PATH, NM,
                             Gio.DBusSignalFlags.NONE, changed)
        self._watch = bus  # a dropped connection loses its subscriptions
        refresh()


def command(conf):
    """`penger place [home|trusted|public|forget]`: show or mark the current network."""
    def run(args, report):
        import sys
        places = Places(conf)
        ssid = current_ssid()
        if args:
            if args[0] not in KINDS + ("forget",) or len(args) > 1:
                sys.exit("usage: penger place [home|trusted|public|forget]")
            if not ssid:
                return report("Not on a Wi-Fi network, so there is nothing to mark.", failed=True)
            places.mark(ssid, None if args[0] == "forget" else args[0])
        if not ssid:
            return report("Not on a Wi-Fi network: the defaults apply.")
        kind = places.marks.get(ssid)
        report(f"“{ssid}” is {'marked ' + kind.capitalize() if kind else 'not marked: the defaults apply'}.")
    return run
