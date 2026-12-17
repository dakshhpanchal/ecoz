"""Follows NetworkManager and drives everything Penger does about the laptop's internet.

One thread with its own GLib main context, woken only by signals: NetworkManager's state,
connectivity and primary-connection changes, new Wi-Fi networks, and changes to the setting files
in ~/.config/penger (an inotify watch). Nothing here polls; the only timers run while the laptop is
actually calling for a hotspot.

The features themselves live in their own modules (penger_hotspot, penger_datasaver,
penger_reverse); this module only tells them what changed.
"""
import threading
import time

import penger_hotspot as hotspot
import penger_nm

WATCHED_FILES = {"hotspot-on", "hotspot-test", hotspot.CONNECTION_FILE}


class NetworkWatch:
    def __init__(self, conf, token, phone_address=lambda: None, log=print, features=()):
        """features: callables taking this watch and returning an object with update(net) and snapshot()."""
        self.conf = conf
        self._factories = list(features)
        self.token = token
        self.phone_address = phone_address
        self.log = log
        self.features = []          # extra feature objects with update(net) / snapshot()
        self._ctx = None
        self._pending = None
        self._offline_since = None
        self._wake = None
        self._snapshot = {}
        self._lock = threading.Lock()
        self.request = None
        self.error = None

    # ---- called from other threads ------------------------------------------------------
    def start(self):
        threading.Thread(target=self._run, daemon=True, name="network").start()

    def snapshot(self):
        """What the app and tray show. Counters (data used) are read now, not when the network last changed."""
        with self._lock:
            result = dict(self._snapshot)
        for feature in list(self.features):
            if hasattr(feature, "live"):
                result.update(feature.live())
        return result

    def invoke(self, fn):
        """Run fn on the network thread."""
        if self._ctx is None:
            return
        from gi.repository import GLib
        source = GLib.idle_source_new()
        source.set_callback(lambda *_: fn() and False)
        source.attach(self._ctx)

    def phone_seen(self, _address=None):
        """The phone just connected: maybe over the phone's hotspot, which is how we learn which network that is."""
        self.invoke(self.changed)

    def phone_needs_internet(self):
        """The phone's "I have no internet" beacon was heard (from the presence thread)."""
        def tell():
            for feature in self.features:
                if hasattr(feature, "phone_needs_internet"):
                    feature.phone_needs_internet()
            self.changed()  # refresh the snapshot
        self.invoke(tell)

    # ---- the network thread ---------------------------------------------------------------
    def after(self, ms, fn):
        return hotspot._after(self._ctx, ms, fn)

    def changed(self):
        """Something changed: look again in a moment (signals come in bursts)."""
        if self._pending is None:
            self._pending = self.after(400, self._evaluate)

    def _run(self):
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except ImportError as e:
            self.error = f"GLib unavailable: {e}"
            return
        self._ctx = GLib.MainContext()
        self._ctx.push_thread_default()
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            self.nm = penger_nm.NetworkManager(bus)
            advertiser = hotspot.Advertiser(self.token, self._ctx)
            self.request = hotspot.HotspotRequest(self.conf, self.nm, advertiser, self.after, self.log)
            for make in self._factories:
                self.features.append(make(self))

            def on_props(_b, _s, _path, _i, _sig, params):
                iface, changed, _ = params.unpack()
                if iface == penger_nm.NM and changed.keys() & {"State", "Connectivity", "PrimaryConnection",
                                                              "ActiveConnections"}:
                    self.changed()

            bus.signal_subscribe(penger_nm.NM, penger_nm.PROPS, "PropertiesChanged", penger_nm.NM_PATH, None,
                                 Gio.DBusSignalFlags.NONE, on_props)

            def on_ap(_b, _s, device_path, _i, _sig, params):
                self.request.access_point_added(device_path, params.unpack()[0])

            bus.signal_subscribe(penger_nm.NM, penger_nm.WIRELESS, "AccessPointAdded", None, None,
                                 Gio.DBusSignalFlags.NONE, on_ap)

            self.conf.mkdir(parents=True, exist_ok=True)
            self._monitor = Gio.File.new_for_path(str(self.conf)).monitor_directory(Gio.FileMonitorFlags.NONE, None)

            def on_file(_m, file, _other, _event):
                if file.get_basename() in self.watched_files():
                    self.changed()

            self._monitor.connect("changed", on_file)
            for feature in self.features:
                if hasattr(feature, "started"):
                    feature.started()
            self._evaluate()
            GLib.MainLoop(self._ctx).run()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"[:160]
            self.log(f"network watch stopped: {self.error}")

    def watched_files(self):
        names = set(WATCHED_FILES)
        for feature in self.features:
            names |= set(getattr(feature, "FILES", ()))
        return names

    def _evaluate(self):
        self._pending = None
        if self._wake:
            self._wake.destroy()
            self._wake = None
        try:
            state, connectivity = self.nm.state(), self.nm.connectivity()
            primary = self.nm.primary()
        except Exception as e:
            self.log(f"network: NetworkManager unavailable: {e}")
            return  # can't tell: don't act on a guess
        now = time.monotonic()
        offline = penger_nm.offline(state, connectivity)
        if not offline:
            self._offline_since = None
        elif self._offline_since is None:
            self._offline_since = now
        long_offline = offline and now - self._offline_since >= hotspot.OFFLINE_AFTER
        wake_in = []
        if offline and not long_offline:
            wake_in.append(hotspot.OFFLINE_AFTER - (now - self._offline_since))

        testing_until = 0.0
        try:
            testing_until = float((self.conf / "hotspot-test").read_text())
        except (OSError, ValueError):
            pass
        testing = time.time() < testing_until
        if testing:
            wake_in.append(testing_until - time.time())
        wanted = (self.conf / "hotspot-on").exists() and long_offline
        self.request.update(call=wanted or testing, join=wanted)
        self.request.learn(primary, self.phone_address())

        net = {"state": state, "connectivity": connectivity, "offline": offline, "primary": primary,
               "hotspot_uuid": hotspot.remembered(self.conf)}
        snapshot = {"offline": offline, "calling_for_hotspot": self.request.calling,
                    "hotspot_connection": hotspot.remembered(self.conf)}
        for feature in self.features:
            try:
                feature.update(net)
                snapshot.update(feature.snapshot())
            except Exception as e:
                self.log(f"network: {type(feature).__name__}: {e}")
        with self._lock:
            self._snapshot = snapshot
        if wake_in:
            self._wake = self.after(int(min(wake_in) * 1000) + 50, self._evaluate)
        return False
