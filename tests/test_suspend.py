"""Suspend after walking away: only after an auto-lock, only while the phone stays away."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_lock


class TestWalkAwaySuspend(unittest.TestCase):
    def setUp(self):
        self.snap = {"state": "away"}
        self.locked = True
        self.minutes = 15
        self.busy = False
        self.suspended = []
        self.s = penger_lock.WalkAwaySuspend(
            lambda: self.snap, lambda: self.locked, lambda: self.suspended.append(1),
            lambda: self.minutes, busy=lambda: self.busy)

    def test_suspends_after_the_wait(self):
        self.s.autolocked(now=100)
        self.assertIsNone(self.s.tick(now=100 + 14 * 60))
        self.assertEqual(self.s.tick(now=100 + 15 * 60), "suspended")
        self.assertIsNone(self.s.tick(now=100 + 30 * 60))  # once
        self.assertEqual(self.suspended, [1])

    def test_never_without_an_autolock(self):
        self.assertIsNone(self.s.tick(now=10_000))
        self.assertEqual(self.suspended, [])

    def test_cancelled_by_coming_back_or_unlocking(self):
        for change in ({"snap": {"state": "near"}}, {"locked": False}, {"snap": None}, {"minutes": None}):
            self.setUp()
            self.s.autolocked(now=0)
            for name, value in change.items():
                setattr(self, name, value)
            self.s.tick(now=60)
            self.snap, self.locked, self.minutes = {"state": "away"}, True, 15
            self.assertIsNone(self.s.tick(now=3600), change)
            self.assertEqual(self.suspended, [])

    def test_waits_while_phone_is_mid_or_a_meeting_runs(self):
        self.s.autolocked(now=0)
        self.snap = {"state": "mid"}
        self.assertIsNone(self.s.tick(now=1000))
        self.snap, self.busy = {"state": "away"}, True
        self.assertIsNone(self.s.tick(now=1001))
        self.busy = False
        self.assertEqual(self.s.tick(now=1002), "suspended")

    def test_off_means_no_countdown(self):
        self.minutes = None
        self.s.autolocked(now=0)
        self.assertIsNone(self.s.locked_at)


class TestSuspendSetting(unittest.TestCase):
    def test_minutes_from_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "suspend-on"
            self.assertIsNone(penger_lock.suspend_minutes(flag))
            flag.write_text("")
            self.assertEqual(penger_lock.suspend_minutes(flag), penger_lock.SUSPEND_AFTER_MINUTES)
            flag.write_text("30")
            self.assertEqual(penger_lock.suspend_minutes(flag), 30)
            flag.write_text("99999")
            self.assertEqual(penger_lock.suspend_minutes(flag), 240)

    def test_command(self):
        import penger_commands
        with tempfile.TemporaryDirectory() as tmp, patch.object(penger_commands, "CONF", Path(tmp)):
            said = []
            penger_commands.COMMANDS["suspend"](["20"], lambda m, failed=False: said.append(m))
            self.assertEqual((Path(tmp) / "suspend-on").read_text(), "20")
            penger_commands.COMMANDS["suspend"](["off"], lambda m, failed=False: said.append(m))
            self.assertFalse((Path(tmp) / "suspend-on").exists())
            self.assertIn("off", said[-1])


if __name__ == "__main__":
    unittest.main()
