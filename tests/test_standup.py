"""Stand-up nudge: counts active minutes, nudges once, and resets only when you really left."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_standup as su


class TestStandUp(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.now, self.idle, self.sent, self.checks = 0.0, 5.0, [], 0

        def idle():
            self.checks += 1
            return self.idle

        self.s = su.StandUp(self.conf, self.moments, lambda e, queue_offline=True: self.sent.append(e),
                            lambda: True, idle, clock=lambda: self.now)

    def run_for(self, seconds, state="near"):
        for _ in range(int(seconds)):
            self.now += 1
            self.moments.tick({"state": state}, now=self.now)

    def states(self):
        return [json.loads(e["value"])["state"] for e in self.sent]

    def test_off_by_default_never_asks_idle(self):
        self.run_for(3600)
        self.assertEqual((self.sent, self.checks), ([], 0))

    def test_nudges_once_then_clears_when_the_phone_walks_away(self):
        (self.conf / su.FLAG).write_text("10")
        self.run_for(11 * 60)
        self.assertEqual(self.states(), ["start"])
        self.assertLess(self.checks, 15)  # about once a minute, not every second
        self.run_for(20 * 60)
        self.assertEqual(self.states(), ["start"])
        self.run_for(90, state="away")
        self.assertEqual(self.states(), ["start", "done"])
        self.assertEqual(self.s.active, 0)

    def test_a_long_idle_is_a_break(self):
        (self.conf / su.FLAG).touch()
        self.run_for(30 * 60)
        self.idle = 400
        self.run_for(61)
        self.assertEqual(self.s.active, 0)


if __name__ == "__main__":
    unittest.main()
