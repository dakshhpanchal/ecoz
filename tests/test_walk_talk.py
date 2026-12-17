"""Walk and talk: the call's hands-free audio moves to the phone when it walks away, and back when it returns."""
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_walktalk as wt

NEAR = {"state": "near", "rssi": -66, "peak_rssi": -64}
AWAY = {"state": "away", "rssi": None, "peak_rssi": None}
FADING = {"state": "mid", "rssi": -86, "peak_rssi": -86}   # weaker than auto-lock's LOCK_DBM for 45 s


class FakeBlueZ:
    def __init__(self, path="/org/bluez/hci0/dev_AA"):
        self.path, self.calls = path, []

    def phone(self):
        return self.path

    def disconnect(self, path):
        self.calls.append(("disconnect", path))

    def connect(self, path):
        self.calls.append(("connect", path))


class TestWalkTalk(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.bluez = FakeBlueZ()
        self.idle = 120
        self.feature = wt.WalkTalk(self.conf, self.moments, idle_seconds=lambda: self.idle, bluez=self.bluez,
                                   run=lambda fn: fn())
        self.t = 0

    def feed(self, snap, seconds):
        for _ in range(seconds):
            self.moments.tick(snap, now=self.t)
            self.t += 1

    def test_walking_away_during_a_call_hands_back_then_returns(self):
        self.feed(NEAR, 3)
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(AWAY, wt.HANDOFF_SECONDS + 1)
        self.assertEqual(self.bluez.calls, [("disconnect", self.bluez.path)])
        self.feed(NEAR, wt.RETURN_SECONDS + 1)
        self.assertEqual(self.bluez.calls[-1], ("connect", self.bluez.path))
        self.assertIsNone(self.feature.handed_back)

    def test_a_weak_peak_counts_as_away(self):
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(FADING, wt.HANDOFF_SECONDS + 1)
        self.assertEqual(self.bluez.calls, [("disconnect", self.bluez.path)])

    def test_short_dip_or_no_call_does_nothing(self):
        self.feed(AWAY, 20)  # no call
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(AWAY, wt.HANDOFF_SECONDS - 2)
        self.feed(NEAR, 3)
        self.feed(AWAY, wt.HANDOFF_SECONDS - 2)
        self.assertEqual(self.bluez.calls, [])

    def test_typing_on_the_laptop_means_you_are_here(self):
        self.idle = 3
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(AWAY, 20)
        self.assertEqual(self.bluez.calls, [])

    def test_off_switch_and_no_bluetooth_call(self):
        (self.conf / wt.FLAG_OFF).touch()
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(AWAY, 20)
        self.assertEqual(self.bluez.calls, [])
        (self.conf / wt.FLAG_OFF).unlink()
        self.bluez.path = None  # the call isn't on the laptop's Bluetooth
        self.feed(AWAY, 20)
        self.assertEqual(self.bluez.calls, [])

    def test_without_return_it_reconnects_only_after_the_call(self):
        (self.conf / wt.FLAG_RETURN_OFF).touch()
        self.moments.emit("call", state="active", number="1", name="")
        self.feed(AWAY, wt.HANDOFF_SECONDS + 1)
        self.feed(NEAR, 10)
        self.assertEqual(self.bluez.calls, [("disconnect", self.bluez.path)])
        self.moments.emit("call", state="ended", number="", name="")
        self.feed(NEAR, wt.RETURN_SECONDS + 1)
        self.assertEqual(self.bluez.calls[-1], ("connect", self.bluez.path))


if __name__ == "__main__":
    unittest.main()
