"""Last seen: the laptop keeps the phone's newest sighting, and writes it only when it matters."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_lastseen as ls
import penger_moments


class TestLastSeen(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.now = 1_000_000.0
        self.connected = False
        self.seen = ls.LastSeen(self.conf, self.moments, lambda: "Cafe", lambda: self.connected,
                                clock=lambda: self.now)

    def saved(self):
        return json.loads((self.conf / ls.FILE).read_text())

    def test_bluetooth_sighting_is_saved_on_arrival_and_departure_only(self):
        self.moments.tick({"state": "near", "rssi": -66.4, "seen_seconds_ago": 2})
        self.assertEqual(self.saved(), {"at": self.now, "ssid": "Cafe", "how": "bluetooth", "rssi": -66})
        (self.conf / ls.FILE).unlink()
        self.now += 5
        self.moments.tick({"state": "near", "rssi": -70, "seen_seconds_ago": 1})
        self.assertFalse((self.conf / ls.FILE).exists())  # not on every tick
        self.assertTrue(self.seen.snapshot()["now"])
        self.now += 60
        self.moments.tick({"state": "away", "rssi": None, "seen_seconds_ago": 61})
        self.assertEqual(self.saved()["at"], self.now - 60)  # the last time it was really seen
        self.assertFalse(self.seen.snapshot()["now"])

    def test_the_connection_counts_without_bluetooth(self):
        self.connected = True
        self.moments.tick(None)
        self.assertEqual(self.saved()["how"], "connection")

    def test_off_records_nothing(self):
        (self.conf / ls.FLAG_OFF).touch()
        self.moments.tick({"state": "near", "rssi": -60, "seen_seconds_ago": 1})
        self.assertIsNone(self.seen.snapshot())

    def test_describe(self):
        self.assertEqual(ls.describe(None), "Not seen yet.")
        now = time.time()
        text = ls.describe({"at": now - 5, "ssid": "Home", "how": "bluetooth", "rssi": -70}, now)
        self.assertEqual(text, "Seen just now on “Home”, by Bluetooth (-70 dBm).")
        self.assertEqual(ls.describe({"at": now, "ssid": None, "how": "connection", "now": True}, now),
                         "Here now off Wi-Fi, connected.")


if __name__ == "__main__":
    unittest.main()
