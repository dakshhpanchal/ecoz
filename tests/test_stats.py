"""Daily stats: counters, desk minutes, midnight reset, the streak and the once-a-minute write."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_stats as ps

NOON = time.mktime((2026, 3, 10, 12, 0, 0, 0, 0, -1))
DAY = 86400


class Clock:
    def __init__(self, t=NOON):
        self.t = t

    def __call__(self):
        return self.t


class TestStats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "stats.json"
        self.clock = Clock()
        self.mono = Clock(1000.0)
        self.idle = 1

    def tearDown(self):
        self.tmp.cleanup()

    def make(self):
        return ps.Stats(self.path, idle_seconds=lambda: self.idle, is_locked=lambda: False,
                        clock=self.clock, mono=self.mono)

    def test_counters_and_unknown_key(self):
        s = self.make()
        s.bump("files_sent")
        s.bump("files_sent")
        s.bump("todos_done")
        self.assertFalse(s.bump("nonsense"))
        snap = s.snapshot()
        self.assertEqual((snap["files_sent"], snap["todos_done"], snap["replies"]), (2, 1, 0))
        self.assertEqual(set(snap), {"desk_minutes", "files_sent", "files_received", "replies", "texts_sent",
                                     "todos_done", "streak_days"})

    def test_writes_at_most_once_a_minute(self):
        s = self.make()
        s.bump("replies")
        self.assertTrue(self.path.exists())          # the first change is written
        self.path.unlink()
        self.clock.t += 30
        s.bump("replies")
        self.assertFalse(self.path.exists())         # too soon
        self.clock.t += 31
        s.bump("replies")
        self.assertEqual(json.loads(self.path.read_text())["replies"], 3)

    def test_flush_writes_pending(self):
        s = self.make()
        s.bump("replies")
        self.clock.t += 5
        s.bump("replies")
        s.flush()
        self.assertEqual(json.loads(self.path.read_text())["replies"], 2)

    def test_desk_minutes_need_near_and_activity(self):
        s = self.make()
        s.on_tick(state="near")                      # first tick only starts the clock
        for _ in range(6):                           # 6 checks of 10 s while typing = 1 minute
            self.mono.t += 10
            s.on_tick(state="near")
        self.assertEqual(s.snapshot()["desk_minutes"], 1)
        self.idle = 600                              # stepped away
        for _ in range(6):
            self.mono.t += 10
            s.on_tick(state="near")
        self.assertEqual(s.snapshot()["desk_minutes"], 1)
        self.idle = 1
        for _ in range(6):                           # phone away: nothing
            self.mono.t += 10
            s.on_tick(state="away")
        self.assertEqual(s.snapshot()["desk_minutes"], 1)

    def test_long_gap_is_not_credited(self):
        s = self.make()
        s.on_tick(state="near")
        self.mono.t += 3600                          # laptop was suspended
        s.on_tick(state="near")
        self.assertEqual(s.snapshot()["desk_minutes"], 0)

    def test_midnight_resets_counters_and_streak_continues(self):
        s = self.make()
        s.bump("files_sent")
        s.add_desk(120)
        self.assertEqual(s.snapshot()["streak_days"], 1)
        self.clock.t += DAY
        snap = s.snapshot()
        self.assertEqual((snap["files_sent"], snap["desk_minutes"]), (0, 0))
        self.assertEqual(snap["streak_days"], 1)     # yesterday still counts
        s.add_desk(60)
        self.assertEqual(s.snapshot()["streak_days"], 2)

    def test_streak_breaks_after_a_missed_day(self):
        s = self.make()
        s.add_desk(60)
        self.clock.t += 3 * DAY
        self.assertEqual(s.snapshot()["streak_days"], 0)
        s.add_desk(60)
        self.assertEqual(s.snapshot()["streak_days"], 1)

    def test_survives_restart_and_bad_file(self):
        s = self.make()
        s.bump("texts_sent")
        s.add_desk(180)
        s.flush()
        again = self.make()
        snap = again.snapshot()
        self.assertEqual((snap["texts_sent"], snap["desk_minutes"], snap["streak_days"]), (1, 3, 1))
        self.path.write_text("{not json")
        self.assertEqual(self.make().snapshot()["texts_sent"], 0)

    def test_pushes_to_the_phone_on_change_at_most_once_a_minute(self):
        s = self.make()
        sent = []
        s.publish = sent.append
        s.bump("replies")
        self.assertEqual(len(sent), 1)               # first change goes out
        self.mono.t += 10
        s.bump("replies")
        self.assertEqual(len(sent), 1)               # too soon
        self.mono.t += 60
        s.bump("replies")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1]["replies"], 3)
        s.push()                                     # nothing changed: nothing sent
        self.assertEqual(len(sent), 2)
        s.push(force=True)                           # a phone just connected
        self.assertEqual(len(sent), 3)

    def test_cli_reads_the_file_when_the_service_is_down(self):
        s = ps.Stats(self.path)                      # real clock, as the CLI reads it
        s.bump("replies")
        s.flush()
        out = []
        ps.cli(Path(self.tmp.name), ["--json"], out.append, fetch=lambda: {})
        self.assertEqual(json.loads(out[0])["replies"], 1)


if __name__ == "__main__":
    unittest.main()
