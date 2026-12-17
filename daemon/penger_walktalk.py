"""Walk and talk: get up during a call heard on the laptop, and the call moves back to the phone.

Call audio reaches the laptop over Bluetooth Hands-Free (HFP), with the phone as the audio gateway.
When the phone walks away during a call, the laptop disconnects that one profile on the phone's
BlueZ device (Device1.DisconnectProfile with the Hands-Free Audio Gateway UUID). Android then routes
the call to the phone's earpiece by itself, before the Bluetooth link starts to break up. When you
come back (and "bring it back" is on), ConnectProfile hands the call to the laptop again; Android
moves an active call to a hands-free device as soon as it connects.

"Away" is judged as auto-lock judges it, on the same readings and thresholds (penger_lock, which
this does not change): the beacon is away, or its strongest reading of the last 45 seconds is weak.
It must hold for HANDOFF_SECONDS, and nothing happens while you are typing on the laptop, so a lean
back in the chair doesn't flip the audio. "Back" is the beacon reading near for RETURN_SECONDS.

What it costs: nothing between calls. The checks run on the existing once-a-second beacon reading
(penger_moments) and return at once unless a call is active or a profile is waiting to be put back.
BlueZ is called only to act, on a short-lived thread.

On by default (it changes where you hear a call, nothing more); `penger walk-talk off` and
`penger walk-talk-return off`.
"""
import threading
import time

import penger_lock

HFP_GATEWAY = "0000111f-0000-1000-8000-00805f9b34fb"  # the phone's Hands-Free Audio Gateway
HANDOFF_SECONDS = 5     # the phone must look away this long during a call
RETURN_SECONDS = 5      # ...and near this long before the call comes back
FLAG_OFF = "walk-talk-off"
FLAG_RETURN_OFF = "walk-talk-return-off"


def looks_away(snap):
    """The same test auto-lock uses for "away", with its thresholds."""
    peak = snap.get("peak_rssi", snap.get("rssi"))
    return snap.get("state") == "away" or (peak is not None and peak < penger_lock.LOCK_DBM)


class BlueZ:
    """The phone's Bluetooth device, found and switched over the system bus."""

    def _bus(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        return Gio.bus_get_sync(Gio.BusType.SYSTEM)

    def phone(self):
        """The object path of a paired, connected device that is a phone's hands-free gateway, or None."""
        from gi.repository import Gio, GLib
        managed = self._bus().call_sync(
            "org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None,
            GLib.VariantType("(a{oa{sa{sv}}})"), Gio.DBusCallFlags.NONE, 4000, None).unpack()[0]
        for path, interfaces in managed.items():
            dev = interfaces.get("org.bluez.Device1") or {}
            if dev.get("Paired") and dev.get("Connected") and HFP_GATEWAY in (dev.get("UUIDs") or []):
                return path
        return None

    def _profile(self, path, method):
        from gi.repository import Gio, GLib
        self._bus().call_sync("org.bluez", path, "org.bluez.Device1", method, GLib.Variant("(s)", (HFP_GATEWAY,)),
                              None, Gio.DBusCallFlags.NONE, 20000, None)

    def disconnect(self, path):
        self._profile(path, "DisconnectProfile")

    def connect(self, path):
        self._profile(path, "ConnectProfile")


class WalkTalk:
    def __init__(self, conf, moments, idle_seconds, bluez=None, log=lambda *_: None, run=None):
        self._conf, self._idle, self._log = conf, idle_seconds, log
        self._bluez = bluez or BlueZ()
        self._run = run or (lambda fn: threading.Thread(target=fn, daemon=True, name="walk-talk").start())
        self._mutex = threading.Lock()
        self.in_call = False
        self.handed_back = None     # the phone's device path while we took its hands-free profile away
        self._away_since = None
        self._near_since = None
        self._busy = False          # a BlueZ call is in flight
        moments.on("call", self.call_changed)
        moments.on("presence", self.presence)
        moments.on("presence-tick", self.presence)

    def enabled(self):
        return not (self._conf / FLAG_OFF).exists()

    def returns(self):
        return not (self._conf / FLAG_RETURN_OFF).exists()

    # ---- the moments ---------------------------------------------------------------------------
    def call_changed(self, state, **_):
        with self._mutex:
            self.in_call = state == "active"
            if state != "active":
                self._away_since = None

    def presence(self, snap=None, now=None, **_):
        if not self.in_call and self.handed_back is None:
            return  # the usual case: no call, nothing to put back
        now = time.monotonic() if now is None else now
        snap = snap or {}
        if self.handed_back is None:
            self._maybe_hand_back(snap, now)
        else:
            self._maybe_bring_back(snap, now)

    def _maybe_hand_back(self, snap, now):
        if not self.enabled() or not looks_away(snap):
            self._away_since = None
            return
        if self._away_since is None:
            self._away_since = now
        if now - self._away_since < HANDOFF_SECONDS or self._busy:
            return
        idle = self._idle()
        if idle is not None and idle < penger_lock.IDLE_BEFORE_LOCK:
            return  # you are typing on the laptop: whatever the phone is doing, you are here
        self._busy = True
        self._run(self._hand_back)

    def _maybe_bring_back(self, snap, now):
        if snap.get("state") != "near":
            self._near_since = None
            return
        if self._near_since is None:
            self._near_since = now
        if now - self._near_since < RETURN_SECONDS or self._busy:
            return
        if self.in_call and not self.returns():
            return  # stays on the phone until the call ends, then hands-free is put back for the next one
        self._busy = True
        self._run(self._bring_back)

    # ---- acting (on a short-lived thread: BlueZ may take seconds) -----------------------------------
    def _hand_back(self):
        try:
            path = self._bluez.phone()
            if path is None:
                return  # the call isn't on the laptop's Bluetooth: nothing to move
            self._bluez.disconnect(path)
            self.handed_back, self._near_since = path, None
            self._log("phone walked away during the call: call audio handed back to the phone")
        except Exception as e:
            self._log(f"couldn't hand the call back: {e}")
            self._away_since = None  # try again after another HANDOFF_SECONDS
        finally:
            self._busy = False

    def _bring_back(self):
        path = self.handed_back
        try:
            self._bluez.connect(path)
            self._log("phone is back: hands-free reconnected" + (", call audio on the laptop" if self.in_call else ""))
        except Exception as e:
            self._log(f"couldn't reconnect hands-free: {e}")
        finally:
            self.handed_back, self._away_since, self._near_since = None, None, None
            self._busy = False
