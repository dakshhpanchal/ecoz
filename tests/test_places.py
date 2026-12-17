"""Places by Wi-Fi network: marks, what each place changes, and reading NetworkManager."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_daemon as d
import penger_lock
import penger_places


class FakeNM:
    """Answers org.freedesktop.DBus.Properties.Get like NetworkManager would."""

    def __init__(self, props):
        self.props = props

    def call_sync(self, _dest, path, _iface, _method, params, *_):
        _iface_name, name = params.unpack()
        reply = MagicMock()
        reply.unpack.return_value = (self.props[(path, name)],)
        return reply


class TestPlaces(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.places = penger_places.Places(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_mark_and_forget(self):
        self.places.mark("Cafe", "public")
        self.assertEqual(penger_places.Places(Path(self.tmp.name)).marks, {"Cafe": "public"})
        self.places.mark("Cafe", None)
        self.assertEqual(self.places.load(), {})
        with self.assertRaises(ValueError):
            self.places.mark("Cafe", "office")

    def test_rules_per_kind(self):
        self.places.mark("Home", "home")
        self.places.mark("Work", "trusted")
        self.places.mark("Cafe", "public")
        expected = {None: (12, False, False), "Home": (12, False, False), "Work": (12, False, True),
                    "Cafe": (penger_places.PUBLIC_LOCK_AFTER, True, True), "Unknown": (12, False, False)}
        for ssid, (lock_after, hide, ask) in expected.items():
            self.places.ssid = ssid
            self.assertEqual((self.places.lock_after(12), self.places.hide_content(), self.places.ask_for_files()),
                             (lock_after, hide, ask), ssid)

    def test_corrupt_file_means_no_marks(self):
        (Path(self.tmp.name) / "places.json").write_text("{nope")
        self.assertEqual(self.places.load(), {})

    def test_current_ssid_from_access_point(self):
        nm = FakeNM({("/org/freedesktop/NetworkManager", "PrimaryConnection"): "/ac/1",
                     ("/org/freedesktop/NetworkManager", "ActiveConnections"): ["/ac/1"],
                     ("/ac/1", "Type"): "802-11-wireless", ("/ac/1", "SpecificObject"): "/ap/7",
                     ("/ap/7", "Ssid"): list(b"Cafe Wi-Fi")})
        self.assertEqual(penger_places.current_ssid(nm), "Cafe Wi-Fi")

    def test_wifi_under_a_vpn_and_wired(self):
        nm = FakeNM({("/org/freedesktop/NetworkManager", "PrimaryConnection"): "/ac/vpn",
                     ("/org/freedesktop/NetworkManager", "ActiveConnections"): ["/ac/vpn", "/ac/1"],
                     ("/ac/vpn", "Type"): "vpn", ("/ac/1", "Type"): "802-11-wireless",
                     ("/ac/1", "SpecificObject"): "/", ("/ac/1", "Id"): "Home"})
        self.assertEqual(penger_places.current_ssid(nm), "Home")
        wired = FakeNM({("/org/freedesktop/NetworkManager", "PrimaryConnection"): "/ac/2",
                        ("/org/freedesktop/NetworkManager", "ActiveConnections"): ["/ac/2"],
                        ("/ac/2", "Type"): "802-3-ethernet"})
        self.assertIsNone(penger_places.current_ssid(wired))


class TestPlaceEffects(unittest.TestCase):
    def test_public_asks_for_files_even_when_confirm_is_off(self):
        places = MagicMock()
        places.ask_for_files.return_value = True
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, "CONFIRM_OFF_FLAG", Path(tmp) / "off"), \
                patch.object(d, "PLACES", places):
            (Path(tmp) / "off").touch()
            self.assertTrue(d.confirm_incoming())
            places.ask_for_files.return_value = False
            self.assertFalse(d.confirm_incoming())

    def test_autolock_uses_the_places_delay(self):
        state = {"snap": {"rssi": -60, "seen_seconds_ago": 1}}
        locked = []
        guard = penger_lock.AutoLock(lambda: state["snap"], lambda: False, lambda: 100, lambda: locked.append(1),
                                     lock_after=lambda: 5)
        for t in range(1, 8):
            guard.tick(now=t)  # near: arms
        state["snap"] = {"rssi": -95, "seen_seconds_ago": 1}
        guard.tick(now=10)
        guard.tick(now=14)
        self.assertEqual(locked, [])
        guard.tick(now=15.5)
        self.assertEqual(locked, [1])

    def test_hidden_banner_keeps_full_list(self):
        places = MagicMock()
        places.hide_content.return_value = True
        notes = d.PhoneNotifications()
        notes._call = MagicMock()
        notes._call.return_value.unpack.return_value = (3,)
        with patch.object(d, "PLACES", places):
            notes.show("k", "Signal", "Alice", "See you at 5", image="/x.png")
        args = notes._call.call_args.args[1]
        self.assertEqual((args[3], args[4], args[6]), ("Signal", "New notification", {}))
        self.assertEqual(notes.listed()[0]["text"], "See you at 5")


if __name__ == "__main__":
    unittest.main()
