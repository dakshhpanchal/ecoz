"""Battery on both devices: when a level is worth sending, when it raises an alert, and the phone's endpoint."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_battery as b


class TestMeaningful(unittest.TestCase):
    def test_first_report_always_counts(self):
        self.assertTrue(b.meaningful(None, 50, False))

    def test_small_drift_is_ignored(self):
        self.assertFalse(b.meaningful({"level": 50, "charging": False}, 47, False))

    def test_five_percent_or_plugging_counts(self):
        self.assertTrue(b.meaningful({"level": 50, "charging": False}, 45, False))
        self.assertTrue(b.meaningful({"level": 50, "charging": False}, 50, True))

    def test_crossing_a_threshold_counts(self):
        self.assertTrue(b.meaningful({"level": 16, "charging": False}, 15, False))
        self.assertTrue(b.meaningful({"level": 79, "charging": True}, 80, True))


class TestAlerts(unittest.TestCase):
    def test_low_fires_once_until_charged(self):
        alerts = b.Alerts()
        self.assertEqual(alerts.update(15, False), "low")
        self.assertIsNone(alerts.update(12, False))
        self.assertIsNone(alerts.update(12, True))   # plugged in: re-armed
        self.assertEqual(alerts.update(11, False), "low")

    def test_full_fires_once_per_charge(self):
        alerts = b.Alerts()
        self.assertIsNone(alerts.update(79, True))
        self.assertEqual(alerts.update(80, True), "full")
        self.assertIsNone(alerts.update(85, True))
        self.assertIsNone(alerts.update(85, False))  # unplugged: re-armed
        self.assertEqual(alerts.update(85, True), "full")

    def test_nothing_while_charging_low(self):
        self.assertIsNone(b.Alerts().update(5, True))


class BatteryCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conf = Path(self._tmp.name)
        self.events, self.notes = [], []
        self.battery = b.Battery(self.conf, self.events.append, lambda t, body: self.notes.append(t))


class TestPhoneReports(BatteryCase):
    def test_low_phone_notifies_the_laptop(self):
        self.battery.phone_report({"level": 14, "charging": False})
        self.assertEqual(self.notes, ["Phone battery at 14%"])

    def test_alerts_can_be_switched_off(self):
        (self.conf / "battery-alerts-off").touch()
        self.battery.phone_report({"level": 14, "charging": False})
        self.assertEqual(self.notes, [])

    def test_unplug_reminder_is_off_by_default(self):
        self.battery.phone_report({"level": 80, "charging": True})
        self.assertEqual(self.notes, [])
        self.battery.phone_report({"level": 70, "charging": False})
        (self.conf / "battery-unplug-on").touch()
        self.battery.phone_report({"level": 80, "charging": True})
        self.assertEqual(self.notes, ["Phone charged to 80%"])

    def test_bad_reports_are_refused(self):
        for bad in ({"level": 101, "charging": False}, {"level": "50", "charging": False},
                    {"level": 50, "charging": "yes"}, {"level": True, "charging": False}, {}):
            with self.assertRaises((ValueError, KeyError)):
                self.battery.phone_report(bad)

    def test_snapshot_hides_the_phone_while_it_is_away(self):
        self.battery.phone_report({"level": 60, "charging": False})
        self.assertEqual(self.battery.snapshot()["phone"]["level"], 60)
        self.assertIsNone(self.battery.snapshot(phone_connected=False)["phone"])

    def test_a_connecting_phone_gets_the_laptop_level(self):
        self.battery.laptop_changed(70, False)
        self.events.clear()
        reply = self.battery.phone_report({"level": 60, "charging": False, "want_laptop": True})
        self.assertEqual(reply["laptop"]["level"], 70)
        self.assertEqual(json.loads(self.events[0]["value"]), {"level": 70, "charging": False})


class TestLaptopChanges(BatteryCase):
    def test_sends_only_meaningful_changes(self):
        for level in (50, 49, 48, 45):
            self.battery.laptop_changed(level, False)
        self.assertEqual([json.loads(e["value"])["level"] for e in self.events], [50, 45])
        self.assertEqual(self.battery.snapshot()["laptop"]["level"], 45)  # the app sees every change

    def test_low_laptop_tells_the_phone(self):
        self.battery.laptop_changed(16, False)
        self.battery.laptop_changed(15, False)
        self.assertEqual(json.loads(self.events[-1]["value"]), {"level": 15, "charging": False, "alert": "low"})


class TestUPower(BatteryCase):
    def test_follows_display_device_signals(self):
        from gi.repository import GLib
        props = {"IsPresent": True, "Type": 2, "Percentage": 55.0, "State": 2}
        handlers = []
        bus = unittest.mock.MagicMock()
        bus.call_sync.return_value = GLib.Variant("(a{sv})", ({
            "IsPresent": GLib.Variant("b", True), "Type": GLib.Variant("u", 2),
            "Percentage": GLib.Variant("d", props["Percentage"]), "State": GLib.Variant("u", 2)},))
        bus.signal_subscribe.side_effect = lambda *a: handlers.append(a[-1])
        with patch("gi.repository.Gio.bus_get_sync", return_value=bus):
            self.assertTrue(self.battery.watch_laptop())
        self.assertEqual(self.battery.snapshot()["laptop"], {**self.battery.laptop, "level": 55, "charging": False})
        changed = GLib.Variant("(sa{sv}as)", (b.DEVICE_IFACE, {"State": GLib.Variant("u", 1)}, []))
        handlers[0](None, None, None, None, None, changed)
        self.assertTrue(self.battery.snapshot()["laptop"]["charging"])
        self.assertTrue(json.loads(self.events[-1]["value"])["charging"])

    def test_no_battery_means_nothing_to_watch(self):
        from gi.repository import GLib
        bus = unittest.mock.MagicMock()
        bus.call_sync.return_value = GLib.Variant("(a{sv})", ({"IsPresent": GLib.Variant("b", False)},))
        with patch("gi.repository.Gio.bus_get_sync", return_value=bus):
            self.assertFalse(self.battery.watch_laptop())
        bus.signal_subscribe.assert_not_called()


class TestEndpoint(unittest.TestCase):
    def test_phone_posts_its_level(self):
        import penger_daemon as d
        body = json.dumps({"level": 42, "charging": True}).encode()
        handler = d.Handler.__new__(d.Handler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        sent = {}
        handler._json = lambda code, obj: sent.update(code=code, obj=obj)
        battery = b.Battery(Path(tempfile.gettempdir()) / "penger-test-none", lambda e: None, lambda *a: None)
        with patch.dict(d.FEATURE_POSTS, {"/v1/battery": battery.phone_report}):
            handler._feature_post(d.FEATURE_POSTS["/v1/battery"])
        self.assertEqual(sent["code"], 200)
        self.assertEqual(battery.snapshot()["phone"]["level"], 42)

    def test_battery_line(self):
        self.assertIsNone(b.battery_line(None))
        self.assertEqual(b.battery_line({"phone": {"level": 54, "charging": True}, "laptop": {"level": 80}}),
                         "Phone 54%, charging · Laptop 80%")


if __name__ == "__main__":
    unittest.main()
