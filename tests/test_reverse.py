"""Sharing the laptop's internet: shared credentials, when it may start, and when it stops."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_presence as presence
import penger_reverse as rev

TOKEN = "pairing-secret"
WIFI = {"path": "/dev/wifi", "iface": "wlan0", "ap_capable": True, "active": "/"}
ETH_PRIMARY = {"uuid": "u", "id": "Wired", "type": "802-3-ethernet", "devices": ["/dev/eth"], "gateway": "10.0.0.1"}
ONLINE = {"offline": False, "connectivity": 4, "primary": ETH_PRIMARY}


class FakeNM:
    def __init__(self, cards=(WIFI,)):
        self.cards = list(cards)
        self.started, self.stopped = [], []
        self.up = True

    def wifi_devices(self):
        return self.cards

    def add_and_activate(self, settings, device):
        self.started.append((settings, device))
        return "/active/9"

    def deactivate(self, path):
        self.stopped.append(path)

    def is_active(self, _path):
        return self.up


class Timer:
    def __init__(self, ms, fn):
        self.ms, self.fn, self.destroyed = ms, fn, False

    def destroy(self):
        self.destroyed = True


class TestCredentials(unittest.TestCase):
    def test_both_sides_derive_the_same_from_the_secret_and_day(self):
        # the same vector is checked by hand against ReverseHotspot.kt's derivation
        ssid, password = rev.credentials(TOKEN, day=20000)
        self.assertEqual((ssid, password), ("Penger-f78a", "66647e00439ee455a6512da7"))
        self.assertRegex(ssid, r"^Penger-[0-9a-f]{4}$")
        self.assertRegex(password, r"^[0-9a-f]{24}$")
        self.assertNotEqual(password, rev.credentials(TOKEN, day=20001)[1])
        self.assertNotEqual(password, rev.credentials("another-secret", day=20000)[1])


class TestReverseHotspot(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        (self.conf / rev.FLAG).touch()
        self.arp = self.conf / "arp"
        self.arp.write_text("IP address       HW type     Flags       HW address            Mask     Device\n")
        self.timers = []
        self.nm = FakeNM()

    def share(self):
        def after(ms, fn):
            self.timers.append(Timer(ms, fn))
            return self.timers[-1]
        s = rev.ReverseHotspot(self.conf, TOKEN, self.nm, after, log=lambda _m: None, arp=self.arp)
        s.update(ONLINE)
        return s

    def test_starts_when_asked_and_online_through_ethernet(self):
        s = self.share()
        with mock.patch.object(rev, "hotspot_settings", side_effect=lambda ssid, pw: {"ssid": ssid, "psk": pw}):
            s.phone_needs_internet()
            s.phone_needs_internet()   # asked again: still one hotspot
        self.assertEqual(len(self.nm.started), 1)
        settings, device = self.nm.started[0]
        self.assertEqual(device, "/dev/wifi")
        self.assertEqual((settings["ssid"], settings["psk"]), rev.credentials(TOKEN))
        self.assertTrue(s.snapshot()["sharing"])

    def test_off_by_default(self):
        (self.conf / rev.FLAG).unlink()
        self.share().phone_needs_internet()
        self.assertEqual(self.nm.started, [])

    def test_never_takes_the_card_the_laptop_is_online_through(self):
        s = self.share()
        s.update({**ONLINE, "primary": {**ETH_PRIMARY, "devices": ["/dev/wifi"]}})
        s.phone_needs_internet()
        self.assertEqual(self.nm.started, [])
        self.assertIn("own internet connection", s.snapshot()["sharing_problem"])

    def test_needs_a_card_that_can_be_an_access_point(self):
        self.nm.cards = [{**WIFI, "ap_capable": False}]
        s = self.share()
        s.phone_needs_internet()
        self.assertEqual(self.nm.started, [])
        self.assertIn("can't run a hotspot", s.snapshot()["sharing_problem"])

    def test_not_while_the_laptop_is_offline(self):
        s = self.share()
        s.update({**ONLINE, "connectivity": 3})
        s.phone_needs_internet()
        self.assertEqual(self.nm.started, [])

    def _started(self):
        s = self.share()
        with mock.patch.object(rev, "hotspot_settings", return_value={}):
            s.phone_needs_internet()
        return s

    def test_stops_when_switched_off_or_offline(self):
        s = self._started()
        (self.conf / rev.FLAG).unlink()
        s.update(ONLINE)
        self.assertEqual(self.nm.stopped, ["/active/9"])
        self.assertTrue(self.timers[-1].destroyed)
        (self.conf / rev.FLAG).touch()
        s = self._started()
        s.update({**ONLINE, "offline": True})
        self.assertEqual(len(self.nm.stopped), 2)

    def test_stops_after_a_while_with_nobody_connected(self):
        s = self._started()
        self.arp.write_text(self.arp.read_text() +
                            "10.42.0.50       0x1         0x2         aa:bb:cc:dd:ee:ff     *        wlan0\n")
        with mock.patch.object(rev.time, "monotonic", return_value=1e9):
            self.timers[-1].fn()
        self.assertEqual(self.nm.stopped, [])            # the phone is connected
        self.arp.write_text(self.arp.read_text().replace(" 0x2 ", " 0x0 "))
        with mock.patch.object(rev.time, "monotonic", return_value=1e9 + rev.IDLE_LIMIT + 1):
            self.timers[-1].fn()
        self.assertEqual(self.nm.stopped, ["/active/9"])


class TestOfflineBeacon(unittest.TestCase):
    def test_the_phones_offline_beacon_is_reported_not_counted_as_presence(self):
        p = presence.Presence(TOKEN)
        asked = []
        p.on_offline_request = lambda: asked.append(1)
        data = presence.beacon_payload(presence.beacon_key(TOKEN), presence.ROLE_PHONE_OFFLINE)
        p._note("/dev/a", {presence.COMPANY_ID: list(data)}, -60)
        p._note("/dev/a", {presence.COMPANY_ID: list(data)}, -60)   # repeats within 10 s are not re-told
        self.assertEqual(asked, [1])
        self.assertEqual(p.snapshot()["state"], "away")

    def test_a_strangers_offline_beacon_is_ignored(self):
        p = presence.Presence(TOKEN)
        asked = []
        p.on_offline_request = lambda: asked.append(1)
        data = presence.beacon_payload(presence.beacon_key("someone-else"), presence.ROLE_PHONE_OFFLINE)
        p._note("/dev/a", {presence.COMPANY_ID: list(data)}, -60)
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
