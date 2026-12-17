"""Share the laptop's internet with the phone when the phone has none.

The phone, with no internet and this switched on, broadcasts its beacon with role 3 (the same tagged
format as its proximity beacon, so only this laptop recognises it). When the laptop hears it and is
itself online, it starts a Wi-Fi hotspot through NetworkManager (shared mode) and the phone joins it
through a Wi-Fi suggestion it already holds.

The credentials never travel: both sides derive the network name and WPA2 password from the pairing
secret and the current UTC day, so there is nothing to send over Bluetooth and nothing to overhear.
They change every day; the phone keeps suggestions for yesterday, today and tomorrow so a hotspot
started near midnight, or a clock a little off, still matches.

The hotspot only starts if the Wi-Fi card can be an access point and is not the laptop's own way
online (sharing would cut the laptop off). NetworkManager forgets the connection as soon as it stops
(it is never saved), and it stops when nobody has used it for a few minutes, when the laptop goes
offline, or when the switch goes off. Off by default.
"""
import hashlib
import hmac
import time
from pathlib import Path

import penger_nm

FLAG = "reverse-hotspot-on"     # file present = share the laptop's internet when the phone asks
CONNECTION_NAME = "Penger internet sharing"
IDLE_CHECK = 60                 # seconds between checks for connected phones, only while sharing
IDLE_LIMIT = 5 * 60             # stop after this long with nobody connected
DAY = 86400


def credentials(token, day=None):
    """(ssid, password) for [day] (UTC days since 1970). The phone derives the same in ReverseHotspot.kt."""
    day = int(time.time() // DAY) if day is None else day
    key = hmac.new(token.encode(), b"penger-share-v1", hashlib.sha256).digest()
    h = hmac.new(key, day.to_bytes(8, "big"), hashlib.sha256).digest()
    return "Penger-" + h[:2].hex(), h[2:14].hex()


def clients(iface, arp=Path("/proc/net/arp")):
    """How many devices are connected through iface, from the kernel's neighbour table (readable without root)."""
    try:
        rows = arp.read_text().splitlines()[1:]
    except OSError:
        return 0
    return sum(1 for row in rows if len(row.split()) >= 6 and row.split()[5] == iface and row.split()[2] == "0x2")


def hotspot_settings(ssid, password):
    from gi.repository import GLib
    v = GLib.Variant
    return {
        "connection": {"id": v("s", CONNECTION_NAME), "type": v("s", "802-11-wireless"),
                       "autoconnect": v("b", False)},
        "802-11-wireless": {"ssid": v("ay", ssid.encode()), "mode": v("s", "ap"), "band": v("s", "bg")},
        "802-11-wireless-security": {"key-mgmt": v("s", "wpa-psk"), "psk": v("s", password),
                                     "proto": v("as", ["rsn"]), "pairwise": v("as", ["ccmp"]),
                                     "group": v("as", ["ccmp"])},
        "ipv4": {"method": v("s", "shared")},
        "ipv6": {"method": v("s", "ignore")},
    }


class ReverseHotspot:
    FILES = (FLAG,)

    def __init__(self, conf, token, nm, after, log=print, arp=Path("/proc/net/arp")):
        self.conf = conf
        self.token = token
        self.nm = nm
        self.after = after
        self.log = log
        self.arp = arp
        self.net = {}
        self.active = None       # NetworkManager's active-connection path while sharing
        self.iface = None
        self.ssid = None
        self.problem = None      # why the last request couldn't be met, for the app
        self._timer = None
        self._last_used = 0.0

    def enabled(self):
        return (self.conf / FLAG).exists()

    def online(self):
        return (not self.net.get("offline", True)) and self.net.get("connectivity") == penger_nm.CONNECTIVITY_FULL

    # ---- from penger_network -------------------------------------------------------------
    def update(self, net):
        self.net = net
        if self.active is None:
            return
        if not self.enabled():
            self.stop("switched off")
        elif not self.nm.is_active(self.active):
            self.stop("it went down")
        elif not self.online():
            self.stop("the laptop lost its internet")

    def phone_needs_internet(self):
        """The phone's role-3 beacon was heard."""
        if not self.enabled() or self.active is not None:
            return
        if not self.online():
            self.problem = "The laptop has no internet to share."
            return
        device = self.pick_device()
        if device is None:
            return
        self.ssid, password = credentials(self.token)
        try:
            self.active = self.nm.add_and_activate(hotspot_settings(self.ssid, password), device["path"])
        except Exception as e:
            self.problem = f"NetworkManager couldn't start the hotspot: {e}"[:200]
            self.log(f"sharing: {self.problem}")
            return
        self.iface = device["iface"]
        self.problem = None
        self._last_used = time.monotonic()
        self._timer = self.after(IDLE_CHECK * 1000, self._idle_check)
        self.log(f"sharing: the phone has no internet; sharing the laptop's on {self.iface}")

    def pick_device(self):
        """A Wi-Fi card that can be an access point and doesn't carry the laptop's own internet."""
        uplink = set((self.net.get("primary") or {}).get("devices", []))
        cards = self.nm.wifi_devices()
        capable = [d for d in cards if d["ap_capable"]]
        free = [d for d in capable if d["path"] not in uplink]
        if not cards:
            self.problem = "This laptop has no Wi-Fi card."
        elif not capable:
            self.problem = "This laptop's Wi-Fi card can't run a hotspot."
        elif not free:
            self.problem = ("The Wi-Fi card is the laptop's own internet connection. Sharing works when the "
                            "laptop is online through Ethernet, USB or a second Wi-Fi card.")
        else:
            return free[0]
        self.log(f"sharing: {self.problem}")
        return None

    def _idle_check(self):
        self._timer = None
        if self.active is None:
            return
        if clients(self.iface, self.arp):
            self._last_used = time.monotonic()
        elif time.monotonic() - self._last_used >= IDLE_LIMIT:
            return self.stop("nobody used it for a while")
        self._timer = self.after(IDLE_CHECK * 1000, self._idle_check)

    def stop(self, why):
        if self._timer:
            self._timer.destroy()
            self._timer = None
        if self.active:
            self.nm.deactivate(self.active)
            self.log(f"sharing: stopped ({why})")
        self.active = self.iface = self.ssid = None

    def snapshot(self):
        return {"sharing": self.active is not None, "sharing_ssid": self.ssid,
                "sharing_problem": self.problem if self.enabled() else None}


def command(conf, args):
    """CLI `penger share-internet [on|off]`. The running service follows the flag file at once."""
    conf.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        (conf / FLAG).touch()
    elif args and args[0] == "off":
        (conf / FLAG).unlink(missing_ok=True)
    elif args:
        raise SystemExit("usage: penger share-internet [on|off]")
    return f"Sharing the laptop's internet when the phone has none is {'on' if (conf / FLAG).exists() else 'off'}."
