"""Reading mode: holds the screen on while the phone is near, and lets go when it moves off."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_reading as rd


class FakeSaver:
    def __init__(self):
        self.calls = []

    def inhibit(self):
        self.calls.append("inhibit")
        return 42

    def uninhibit(self, cookie):
        self.calls.append(("uninhibit", cookie))


class TestReading(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.moments.locked = False
        self.saver, self.now, self.idle, self.battery = FakeSaver(), 0.0, 30.0, None
        self.r = rd.ReadingMode(self.conf, self.moments, lambda: self.idle, lambda: self.battery,
                                screensaver=self.saver, clock=lambda: self.now)

    def tick(self, state, seconds=1):
        for _ in range(seconds):
            self.now += 1
            self.moments.tick({"state": state}, now=self.now)

    def test_off_by_default(self):
        self.tick("near", 30)
        self.assertEqual(self.saver.calls, [])

    def test_holds_while_near_and_lets_go_at_once_when_it_moves(self):
        (self.conf / rd.FLAG).touch()
        self.tick("near", 3)
        self.assertEqual(self.saver.calls, ["inhibit"])
        self.tick("mid")
        self.assertEqual(self.saver.calls, ["inhibit", ("uninhibit", 42)])

    def test_ends_after_long_idle_and_skips_low_battery(self):
        (self.conf / rd.FLAG).touch()
        self.tick("near", 3)
        self.idle = rd.MAX_IDLE + 1
        self.tick("near", rd.CHECK_EVERY + 1)
        self.assertEqual(self.saver.calls[-1], ("uninhibit", 42))
        self.idle, self.battery = 5, {"level": 10, "charging": False}
        self.tick("near", rd.CHECK_EVERY + 1)
        self.assertEqual(len(self.saver.calls), 2)


if __name__ == "__main__":
    unittest.main()
