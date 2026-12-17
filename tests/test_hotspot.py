"""The hotspot request: its advertiser's timers, learning the phone's hotspot, and joining it at once."""
import re
import tempfile
import threading
import unittest
from pathlib import Path

import sys
DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))

import penger_hotspot
import penger_nm

UUID = "f76cdcc1-f5bd-4cf9-bdce-38bf47d19616"


class TestAdvertiserTimers(unittest.TestCase):
    def test_after_fires_on_the_threads_own_context(self):
        from gi.repository import GLib
        fired = threading.Event()

        def run():
            ctx = GLib.MainContext()
            ctx.push_thread_default()
            loop = GLib.MainLoop(ctx)
            penger_hotspot._after(ctx, 20, fired.set)
            penger_hotspot._after(ctx, 500, loop.quit)
            loop.run()

        thread = threading.Thread(target=run)
        thread.start()
        thread.join(3)
        self.assertTrue(fired.is_set(), "timer never ran: it was attached to a context nobody iterates")

    def test_no_timers_on_the_global_default_context(self):
        # GLib.timeout_add/idle_add attach to the process-wide default context, which the service never runs
        for name in ("penger_hotspot.py", "penger_network.py", "penger_nm.py"):
            source = (DAEMON / name).read_text()
            self.assertEqual(re.findall(r"GLib\.(?:timeout_add|idle_add)\w*\(", source), [], name)


class FakeNM:
    def __init__(self, visible=()):
        self.visible = set(visible)
        self.scans, self.activated = [], []

    def ssid_of(self, uuid):
        return "Pixel" if uuid == UUID else None

    def wifi_devices(self):
        return [{"path": "/dev/wifi", "iface": "wlan0", "ap_capable": True, "active": "/"}]

    def visible_ssids(self, _dev):
        return self.visible

    def request_scan(self, dev):
        self.scans.append(dev)

    def access_point_ssid(self, ap):
        return {"/ap/1": "Pixel", "/ap/2": "Cafe"}.get(ap)

    def activate(self, uuid, dev):
        self.activated.append((uuid, dev))


class FakeAdvertiser:
    wanted = False

    def set_wanted(self, wanted):
        self.wanted = wanted


class Timer:
    def __init__(self, ms, fn):
        self.ms, self.fn, self.destroyed = ms, fn, False

    def destroy(self):
        self.destroyed = True


class TestHotspotRequest(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.timers = []
        self.nm = FakeNM()
        self.adv = FakeAdvertiser()

    def request(self):
        def after(ms, fn):
            self.timers.append(Timer(ms, fn))
            return self.timers[-1]
        return penger_hotspot.HotspotRequest(self.conf, self.nm, self.adv, after, log=lambda _m: None)

    def test_learns_the_network_whose_gateway_is_the_phone(self):
        r = self.request()
        wifi = {"uuid": UUID, "id": "Pixel", "type": "802-11-wireless", "gateway": "10.0.0.1"}
        self.assertFalse(r.learn(wifi, "192.168.1.20"))
        self.assertIsNone(penger_hotspot.remembered(self.conf))
        self.assertFalse(r.learn({**wifi, "type": "802-3-ethernet"}, "10.0.0.1"))
        self.assertTrue(r.learn(wifi, "10.0.0.1"))
        self.assertEqual(penger_hotspot.remembered(self.conf), UUID)

    def test_a_choice_is_not_overwritten_by_learning(self):
        penger_hotspot.remember(self.conf, UUID)
        other = {"uuid": "00000000-0000-0000-0000-000000000000", "id": "x", "type": "802-11-wireless",
                 "gateway": "10.0.0.1"}
        self.assertFalse(self.request().learn(other, "10.0.0.1"))
        self.assertEqual(penger_hotspot.remembered(self.conf), UUID)

    def test_joins_when_the_hotspot_appears(self):
        penger_hotspot.remember(self.conf, UUID)
        r = self.request()
        r.update(call=True, join=True)
        self.assertTrue(self.adv.wanted)
        self.assertEqual(self.nm.scans, ["/dev/wifi"])      # scans at once
        self.assertEqual(self.nm.activated, [])
        r.access_point_added("/dev/wifi", "/ap/2")           # someone else's network
        self.assertEqual(self.nm.activated, [])
        r.access_point_added("/dev/wifi", "/ap/1")
        self.assertEqual(self.nm.activated, [(UUID, "/dev/wifi")])
        r.access_point_added("/dev/wifi", "/ap/1")           # not again straight away
        self.assertEqual(len(self.nm.activated), 1)

    def test_joins_a_hotspot_already_in_the_scan_list(self):
        penger_hotspot.remember(self.conf, UUID)
        self.nm.visible = {"Pixel"}
        self.request().update(call=True, join=True)
        self.assertEqual(self.nm.activated, [(UUID, "/dev/wifi")])

    def test_a_test_broadcasts_but_never_switches_networks(self):
        penger_hotspot.remember(self.conf, UUID)
        self.nm.visible = {"Pixel"}
        r = self.request()
        r.update(call=True, join=False)
        self.assertTrue(self.adv.wanted)
        self.assertEqual(self.nm.activated, [])
        self.assertEqual(self.timers, [])

    def test_scanning_slows_then_stops_once_online(self):
        penger_hotspot.remember(self.conf, UUID)
        r = self.request()
        r.update(call=True, join=True)
        timer = self.timers[-1]
        self.assertEqual(timer.ms, penger_hotspot.SCAN_FAST * 1000)
        r.update(call=False, join=False)
        self.assertTrue(timer.destroyed)
        self.assertFalse(self.adv.wanted)

    def test_without_a_known_hotspot_it_only_calls(self):
        r = self.request()
        r.update(call=True, join=True)
        self.assertTrue(self.adv.wanted)
        r.access_point_added("/dev/wifi", "/ap/1")
        self.assertEqual(self.nm.activated, [])

    def test_offline_states(self):
        self.assertTrue(penger_nm.offline(20, 0))
        self.assertTrue(penger_nm.offline(50, 4))
        self.assertTrue(penger_nm.offline(70, 3))
        self.assertFalse(penger_nm.offline(70, 4))
        self.assertFalse(penger_nm.offline(70, 0))   # no internet check configured: trust the link


if __name__ == "__main__":
    unittest.main()
