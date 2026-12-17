"""Live activities: one desktop notification per item, replaced in place, throttled, and filtered by app."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_live


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Reply:
    def __init__(self, n):
        self.n = n

    def unpack(self):
        return (self.n,)


class TestLiveItems(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conf = Path(self._tmp.name)
        self.calls = []
        self.clock = Clock()
        self.hidden = False
        self.next_id = 40

        def call(method, args, fmt, reply):
            self.calls.append((method, args))
            if method == "Notify":
                self.next_id += 1
                return Reply(args[1] or self.next_id)
            return None

        self.live = penger_live.LiveItems(self.conf, call, hidden=lambda: self.hidden, clock=self.clock)

    def item(self, value=10, **extra):
        return {"key": "0|com.ubercab|1", "package": "com.ubercab", "app": "Uber", "title": "Driver arriving",
                "text": "Toyota Prius", "progress": {"value": value, "max": 100}, **extra}

    def notifies(self):
        return [args for method, args in self.calls if method == "Notify"]

    def test_one_notification_replaced_in_place(self):
        self.live.report(self.item(10))
        self.clock.now += 3
        self.live.report(self.item(50))
        first, second = self.notifies()
        self.assertEqual(first[1], 0)
        self.assertEqual(second[1], 41)  # replaces_id of the first
        self.assertIn("50%", second[4])
        self.assertEqual(second[6]["value"].unpack(), 50)

    def test_throttled_but_listed(self):
        self.live.report(self.item(10))
        self.clock.now += 0.5
        self.live.report(self.item(20))
        self.assertEqual(len(self.notifies()), 1)
        self.assertEqual(self.live.snapshot()[0]["percent"], 20)
        self.clock.now += 3
        self.live.report(self.item(30))
        self.assertEqual(len(self.notifies()), 2)

    def test_unchanged_is_not_shown_again(self):
        self.live.report(self.item(10))
        self.clock.now += 5
        self.live.report(self.item(10))
        self.assertEqual(len(self.notifies()), 1)

    def test_removed_closes_it(self):
        self.live.report(self.item())
        self.live.report({"key": "0|com.ubercab|1", "removed": True})
        self.assertEqual(self.calls[-1], ("CloseNotification", (41,)))
        self.assertEqual(self.live.snapshot(), [])

    def test_disconnect_clears(self):
        self.live.report(self.item())
        self.live.phone_disconnected()
        self.assertEqual(self.live.snapshot(), [])
        self.assertEqual(self.calls[-1][0], "CloseNotification")

    def test_deny_and_allow_lists(self):
        penger_live.write_list(self.conf / penger_live.DENY_FILE, ["com.ubercab"])
        self.assertEqual(self.live.report(self.item()), {"blocked": True})
        self.assertEqual(self.notifies(), [])
        penger_live.write_list(self.conf / penger_live.DENY_FILE, [])
        penger_live.write_list(self.conf / penger_live.ALLOW_FILE, ["com.doordash"])
        self.assertEqual(self.live.report(self.item()), {"blocked": True})
        penger_live.write_list(self.conf / penger_live.ALLOW_FILE, ["com.ubercab"])
        self.assertEqual(self.live.report(self.item()), {})
        self.assertIn("com.ubercab Uber", penger_live.read_list(self.conf / penger_live.SEEN_FILE))

    def test_switched_off(self):
        (self.conf / penger_live.OFF_FLAG).touch()
        self.assertEqual(self.live.report(self.item()), {"blocked": True})

    def test_closing_it_here_mutes_it(self):
        self.live.report(self.item(10))
        self.live.closed(41, 2)
        self.clock.now += 5
        self.live.report(self.item(60))
        self.assertEqual(len(self.notifies()), 1)
        self.assertEqual(len(self.live.snapshot()), 1)

    def test_public_place_hides_content(self):
        self.hidden = True
        self.live.report(self.item())
        self.assertEqual(self.notifies()[0][3], "Live activity")
        self.assertEqual(self.live.snapshot()[0]["title"], "")

    def test_bad_items_refused(self):
        for bad in ({"key": "k"}, {"key": "k", "package": "p", "progress": {"value": -1, "max": 10}},
                    {"key": "k", "package": "p", "chrono": {"when": "soon"}}):
            with self.assertRaises((ValueError, KeyError, TypeError, AttributeError)):
                self.live.report(bad)

    def test_chronometer_line(self):
        item = penger_live.clean({"key": "k", "package": "p", "chrono": {"when": 1_700_000_000_000, "countdown": True}})
        self.assertTrue(penger_live.describe(item).startswith("Ends at "))

    def test_lines_for_sidebar(self):
        self.live.report(self.item(25))
        lines = penger_live.lines({"live": self.live.snapshot()})
        self.assertEqual(lines, ["Uber: Driver arriving · Toyota Prius · 25%"])

    def test_cli_lists(self):
        out = []
        penger_live.command(self.conf)(["deny", "com.a", "com.b"], out.append)
        self.assertEqual(penger_live.read_list(self.conf / penger_live.DENY_FILE), ["com.a", "com.b"])
        penger_live.command(self.conf)(["clear"], out.append)
        self.assertFalse((self.conf / penger_live.DENY_FILE).exists())


if __name__ == "__main__":
    unittest.main()
