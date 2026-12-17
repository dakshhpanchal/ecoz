"""Lets the laptop ask the phone for a hotspot when it has no internet, and join it the moment it is up.

Android won't let an app switch the hotspot on, so the best the laptop can do is call out: it
broadcasts a Bluetooth beacon of its own (role 2, the same tagged format the phone uses, so only
your phone recognises it and a bystander can't follow it). The phone shows a notification that opens
the hotspot switch.

Once you flip it, the laptop joins straight away rather than at NetworkManager's next scan (up to two
minutes away, or never, if autoconnect gave up after earlier failures): while it calls, it asks the
Wi-Fi card to scan every few seconds, and the instant NetworkManager reports the phone's network
(its AccessPointAdded signal), it activates the saved connection. The phone's hotspot itself is the
"it's on" signal, so the phone needs no second message.

The laptop learns which saved connection is the phone's hotspot by itself: the first time it is
connected to a network whose gateway is the phone's address. The user can also pick it in Settings.

Nothing is broadcast while the laptop is online, and nothing at all unless the user switched it on.
"""
import re
import time

import penger_presence as presence

ADVERT_PATH = "/app/penger/advert0"
ADVERT_IFACE = "org.bluez.LEAdvertisement1"
OFFLINE_AFTER = 3     # seconds without internet before calling for a hotspot
REFRESH = 25          # re-register with a fresh tag this often (tags change every 30 s)
SCAN_FAST = 10        # seconds between Wi-Fi scans while calling, for the first SCAN_FAST_FOR seconds
SCAN_FAST_FOR = 300
SCAN_SLOW = 60        # after that, the phone probably isn't coming: scan rarely
JOIN_GAP = 15         # seconds between two attempts to join

CONNECTION_FILE = "hotspot-connection"   # the UUID of the saved connection that is the phone's hotspot
UUID = re.compile(r"[0-9a-fA-F-]{36}")

_XML = f"""<node><interface name="{ADVERT_IFACE}">
  <method name="Release"/>
  <property name="Type" type="s" access="read"/>
  <property name="ManufacturerData" type="a{{qv}}" access="read"/>
  <property name="Includes" type="as" access="read"/>
  <property name="MinInterval" type="u" access="read"/>
  <property name="MaxInterval" type="u" access="read"/>
</interface></node>"""


def _after(ctx, ms, fn):
    """Run fn once, ms milliseconds from now, on the main context ctx. Returns the source (destroy() cancels it).

    Not GLib.timeout_add: that attaches to the process-wide default context, which the service never
    runs, so the call would never happen.
    """
    from gi.repository import GLib
    source = GLib.timeout_source_new(ms)
    source.set_callback(lambda *_: fn() and False)
    source.attach(ctx)
    return source


def remembered(conf):
    """The UUID of the phone's hotspot connection, or None if not learned or picked yet."""
    try:
        uuid = (conf / CONNECTION_FILE).read_text().strip()
    except OSError:
        return None
    return uuid if UUID.fullmatch(uuid) else None


def remember(conf, uuid):
    conf.mkdir(parents=True, exist_ok=True)
    if uuid:
        (conf / CONNECTION_FILE).write_text(uuid + "\n")
    else:
        (conf / CONNECTION_FILE).unlink(missing_ok=True)


class Advertiser:
    """Broadcasts the laptop's beacon through BlueZ while set_wanted(True). Runs on the caller's GLib context."""

    def __init__(self, token, ctx, role=presence.ROLE_LAPTOP, path=ADVERT_PATH, interval_ms=(100, 150)):
        """role, path and interval let another feature broadcast its own beacon beside this one."""
        self._key = presence.beacon_key(token)
        self._ctx = ctx
        self._role, self._path, self._interval = role, path, interval_ms
        self._wanted = False
        self._bus = self._adapter = self._node = None
        self._reg_id = None
        self._timer = None
        self._payload = b""
        self.active = False
        self.error = None

    def set_wanted(self, wanted):
        if wanted == self._wanted:
            return
        self._wanted = wanted
        if wanted:
            self._register()
            self._timer = _every(self._ctx, REFRESH * 1000, self._refresh)  # only while broadcasting
        else:
            if self._timer:
                self._timer.destroy()
                self._timer = None
            self._unregister()

    def _ensure(self):
        if self._adapter:
            return True
        from gi.repository import Gio, GLib
        self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        managed = self._bus.call_sync("org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                                      None, GLib.VariantType("(a{oa{sa{sv}}})"), Gio.DBusCallFlags.NONE, 4000,
                                      None).unpack()[0]
        self._adapter = next((p for p, i in managed.items() if "org.bluez.LEAdvertisingManager1" in i), None)
        if self._adapter is None:
            self.error = "Bluetooth can't advertise"
            return False
        self._node = Gio.DBusNodeInfo.new_for_xml(_XML)
        return True

    def _get_property(self, _c, _s, _p, _i, name):
        from gi.repository import GLib
        if name == "Type":
            return GLib.Variant("s", "peripheral")
        if name in ("MinInterval", "MaxInterval"):
            return GLib.Variant("u", self._interval[0 if name == "MinInterval" else 1])  # ms
        if name == "Includes":
            return GLib.Variant("as", [])
        return GLib.Variant("a{qv}", {presence.COMPANY_ID: GLib.Variant("ay", self._payload)})

    def _on_method(self, _c, _s, _p, _i, _method, _params, invocation):
        invocation.return_value(None)  # Release: BlueZ dropped us; the next refresh registers again
        self.active = False

    def _done(self, source, result, what):
        # BlueZ reads our properties while this call is open, so it must not block the loop
        from gi.repository import GLib
        try:
            source.call_finish(result)
            if what == "register":
                self.active = True
                self.error = None
        except GLib.Error as e:
            self.error = str(e).split(": ")[-1][:120]
            self.active = False

    def _register(self):
        from gi.repository import Gio, GLib
        try:
            if not self._wanted or self._reg_id is not None or not self._ensure():
                return
            self._payload = presence.beacon_payload(self._key, self._role)
            self._reg_id = self._bus.register_object(self._path, self._node.interfaces[0], self._on_method,
                                                     self._get_property, None)
            self._bus.call("org.bluez", self._adapter, "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement",
                           GLib.Variant("(oa{sv})", (self._path, {})), None, Gio.DBusCallFlags.NONE, 8000, None,
                           self._done, "register")
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"[:160]

    def _unregister(self):
        from gi.repository import Gio, GLib
        if self._reg_id is None:
            return
        self._bus.call("org.bluez", self._adapter, "org.bluez.LEAdvertisingManager1", "UnregisterAdvertisement",
                       GLib.Variant("(o)", (self._path,)), None, Gio.DBusCallFlags.NONE, 4000, None,
                       lambda *_: None, "unregister")
        self._bus.unregister_object(self._reg_id)
        self._reg_id = None
        self.active = False

    def _refresh(self):
        """BlueZ reads properties only when registering: re-register to rotate the tag."""
        self._unregister()
        _after(self._ctx, 250, self._register)
        return True


def _every(ctx, ms, fn):
    """Run fn every ms milliseconds on ctx while it returns True."""
    from gi.repository import GLib
    source = GLib.timeout_source_new(ms)
    source.set_callback(lambda *_: bool(fn()))
    source.attach(ctx)
    return source


class HotspotRequest:
    """Calls for the phone's hotspot while the laptop is offline, and joins it as soon as it appears.

    nm is a penger_nm.NetworkManager; advertiser has set_wanted(); after(ms, fn) schedules fn once
    on the network thread and returns something with destroy().
    """

    def __init__(self, conf, nm, advertiser, after, log=print):
        self.conf = conf
        self.nm = nm
        self.advertiser = advertiser
        self.after = after
        self.log = log
        self.calling = False
        self._joining = False      # may join (really offline, not just a test)
        self._since = 0.0
        self._scan_timer = None
        self._last_join = 0.0
        self._target = None        # (uuid, ssid) of the phone's hotspot while calling

    # ---- learning which connection is the phone's hotspot ------------------------------------
    def learn(self, primary, phone_address):
        """If the laptop is on Wi-Fi whose gateway is the phone, that connection is the phone's hotspot."""
        if remembered(self.conf) or not primary or not phone_address:
            return False
        if primary.get("type") != "802-11-wireless" or primary.get("gateway") != phone_address:
            return False
        remember(self.conf, primary["uuid"])
        self.log(f"hotspot: {primary['id']} is the phone's hotspot")
        return True

    # ---- calling ----------------------------------------------------------------------------
    def update(self, call, join):
        """call: broadcast the request. join: also join the phone's hotspot when it shows up (false during a test)."""
        self.advertiser.set_wanted(call)
        if call and not self.calling:
            self.log("hotspot: calling for the phone's hotspot")
            self._since = time.monotonic()
        elif not call and self.calling:
            self.log("hotspot: back online")
        self.calling = call
        joining = call and join
        if joining and not self._joining:
            self._joining = True
            uuid = remembered(self.conf)
            ssid = self.nm.ssid_of(uuid) if uuid else None
            self._target = (uuid, ssid) if ssid else None
            self._scan()   # it may already be in the list
        elif not joining and self._joining:
            self._joining = False
            self._target = None
            if self._scan_timer:
                self._scan_timer.destroy()
                self._scan_timer = None

    def _scan(self):
        """Look for the hotspot among networks already seen, then ask the cards for a fresh scan."""
        self._scan_timer = None
        if not self._joining:
            return
        for dev in self.nm.wifi_devices():
            if self._target and self._target[1] in self.nm.visible_ssids(dev["path"]):
                self._join(dev["path"])
            self.nm.request_scan(dev["path"])
        fast = time.monotonic() - self._since < SCAN_FAST_FOR
        self._scan_timer = self.after((SCAN_FAST if fast else SCAN_SLOW) * 1000, self._scan)

    def access_point_added(self, device_path, ap_path):
        """NetworkManager saw a new network. If it's the phone's hotspot, join it now."""
        if self._joining and self._target and self.nm.access_point_ssid(ap_path) == self._target[1]:
            self._join(device_path)

    def _join(self, device_path):
        now = time.monotonic()
        if now - self._last_join < JOIN_GAP:
            return
        self._last_join = now
        uuid, ssid = self._target
        try:
            self.nm.activate(uuid, device_path)
            self.log(f"hotspot: joining {ssid}")
        except Exception as e:
            self.log(f"hotspot: couldn't join {ssid}: {e}")


def saved_networks():
    """[(uuid, name, ssid)] of saved Wi-Fi networks, for choosing the phone's hotspot. [] if NetworkManager can't be asked."""
    try:
        from gi.repository import Gio
        import penger_nm
        return penger_nm.NetworkManager(Gio.bus_get_sync(Gio.BusType.SYSTEM)).saved_wifi()
    except Exception:
        return []


def network_command(conf, args):
    """CLI `penger hotspot network [<name>|auto]`: show or set which saved network is the phone's hotspot."""
    networks = saved_networks()
    if args and args[0] == "auto":
        remember(conf, None)
        return "The laptop will learn the phone's hotspot the next time it joins it."
    if args:
        name = " ".join(args)
        match = next((n for n in networks if name in (n[1], n[2])), None)
        if match is None:
            raise SystemExit(f"No saved Wi-Fi network called {name!r}. Saved: "
                             + (", ".join(n[1] for n in networks) or "none"))
        remember(conf, match[0])
    uuid = remembered(conf)
    name = next((n[1] for n in networks if n[0] == uuid), None)
    if uuid is None:
        return "The phone's hotspot isn't known yet: the laptop learns it the first time it joins it."
    return f"The phone's hotspot is {name or 'a network that is no longer saved'}."
