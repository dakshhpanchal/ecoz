"""Home page logic: what Penger does for a given status, and what he says."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from penger_ui.home import headline  # noqa: E402
from penger_ui.mascot import mood  # noqa: E402


def status(**kw):
    return {"paired": True, "phone_connected": True, "battery": {"phone": {"level": 60, "charging": False}},
            "transfers": [], "call": None, **kw}


class TestMood(unittest.TestCase):
    def test_resting_states(self):
        self.assertEqual(mood(status())[0], "idle")
        self.assertEqual(mood(status(phone_connected=False))[0], "sleep")
        self.assertEqual(mood(None)[0], "sleep")
        self.assertEqual(mood(status(call={"state": "ringing"}))[0], "alert")
        self.assertEqual(mood(status(battery={"phone": {"level": 9, "charging": False}}))[0], "alert")
        self.assertEqual(mood(status(battery={"phone": {"level": 9, "charging": True}}))[0], "idle")
        self.assertEqual(mood(status(transfers=[{"state": "receiving", "name": "a", "time": 1}]))[0], "busy")

    def test_waves_when_the_phone_connects(self):
        self.assertEqual(mood(status(), status(phone_connected=False))[1], "wave")
        self.assertIsNone(mood(status(), status())[1])
        self.assertIsNone(mood(status())[1])          # the first status is no event

    def test_cheers_when_a_file_lands_or_the_battery_fills(self):
        done = {"state": "done", "name": "a.txt", "time": 5}
        self.assertEqual(mood(status(transfers=[done]), status())[1], "cheer")
        self.assertIsNone(mood(status(transfers=[done]), status(transfers=[done]))[1])
        full = status(battery={"phone": {"level": 100, "charging": True}})
        self.assertEqual(mood(full, status())[1], "cheer")
        self.assertIsNone(mood(full, full)[1])


class TestHeadline(unittest.TestCase):
    def test_words(self):
        self.assertIn("asleep", headline(None)[0])
        self.assertIn("out of reach", headline(status(phone_connected=False))[0])
        self.assertIn("pair", headline(status(paired=False, phone_connected=False))[1].lower())
        self.assertIn("here", headline(status(phone_address="10.0.0.2"))[0])


if __name__ == "__main__":
    unittest.main()
