"""Desk mode: phone near and laptop in use, with slower leaving than entering."""
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_desk


class TestDesk(unittest.TestCase):
    def setUp(self):
        self.snap = {"state": "near"}
        self.idle = 5
        self.locked = False
        self.desk = penger_desk.Desk(lambda: self.snap, lambda: self.idle, lambda: self.locked)

    def test_near_and_in_use_enters(self):
        self.assertTrue(self.desk.evaluate())

    def test_mid_does_not_enter_but_does_not_leave(self):
        self.snap = {"state": "mid"}
        self.assertFalse(self.desk.evaluate())
        self.snap = {"state": "near"}
        self.assertTrue(self.desk.evaluate())
        self.snap = {"state": "mid"}
        self.idle = 120
        self.assertTrue(self.desk.evaluate())  # a pause to think

    def test_leaves_when_away_locked_or_idle(self):
        for change in ({"snap": {"state": "away"}}, {"locked": True}, {"idle": 400}, {"snap": None}):
            self.setUp()
            self.assertTrue(self.desk.evaluate())
            for name, value in change.items():
                setattr(self, name, value)
            self.assertFalse(self.desk.evaluate(), change)

    def test_unknown_idle_never_enters(self):
        self.idle = None
        self.assertFalse(self.desk.evaluate())


if __name__ == "__main__":
    unittest.main()
